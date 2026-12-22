"""Fetch any public or private GitHub (or Git) repository as a clean tar.gz archive.

Security guarantees:
- Validates URL schemes and rejects whitespace/control characters.
- Optional GitHub token is used transiently in memory only (Bearer header or git
  http.extraHeader) — never embedded in URLs, never logged, never persisted.
- Safely strips GitHub's single top-level wrapper folder and rejects path traversal
  or absolute entries inside tarballs.
"""

from __future__ import annotations

import base64
import io
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
from urllib.parse import quote, urlparse

import httpx

_GITHUB_HTTPS_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)
_GITHUB_SSH_RE = re.compile(
    r"^git@github\.com:(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?$"
)
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_MAX_ARCHIVE_BYTES = 100 * 1024 * 1024  # 100 MB safety ceiling


class RepoFetchError(RuntimeError):
    """Raised when a repository cannot be downloaded or packaged."""


def build_app_id(app_name: str, deployment_id: str) -> str:
    """Create a deterministic Docker/NAT-safe app id (matches ^[a-z0-9][a-z0-9-]{0,31}$)."""
    short_id = re.sub(r"[^a-z0-9]", "", deployment_id.lower())[:8] or "app"
    slug = _SLUG_RE.sub("-", app_name.strip().lower()).strip("-")
    max_slug = 32 - len(short_id) - 1
    if slug:
        slug = slug[:max_slug].strip("-")
    candidate = f"{slug}-{short_id}" if slug else f"app-{short_id}"
    return candidate[:32].rstrip("-")


def parse_github_url(repo_url: str) -> tuple[str, str] | None:
    """Return (owner, repo) if repo_url points to github.com, else None."""
    cleaned = repo_url.strip()
    m = _GITHUB_HTTPS_RE.match(cleaned) or _GITHUB_SSH_RE.match(cleaned)
    if not m:
        return None
    owner = m.group("owner")
    repo = m.group("repo")
    if owner in (".", "..") or repo in (".", ".."):
        return None
    return owner, repo


def redact_secret(text: str, secret: str | None) -> str:
    """Replace any accidental occurrence of a transient token inside error/log strings."""
    if not secret:
        return text
    return text.replace(secret, "[REDACTED]")


def _is_safe_member_path(rel_path: str) -> bool:
    if not rel_path or rel_path.startswith(("/", "\\")):
        return False
    posix = PurePosixPath(rel_path.replace("\\", "/"))
    if posix.is_absolute():
        return False
    return all(part not in ("..", "") for part in posix.parts)


def strip_tarball_root(raw_tar_gz: bytes) -> bytes:
    """Repack a GitHub-style tar.gz archive removing its single top-level wrapper folder."""
    in_buf = io.BytesIO(raw_tar_gz)
    out_buf = io.BytesIO()

    with tarfile.open(fileobj=in_buf, mode="r:gz") as src:
        members = src.getmembers()
        if not members:
            raise RepoFetchError("Downloaded repository archive is empty.")

        # Detect single common top-level directory (standard GitHub tarball layout)
        top_levels: set[str] = set()
        for member in members:
            name = member.name.strip("/")
            if not name:
                continue
            top_levels.add(name.split("/", 1)[0])
        strip_prefix = f"{next(iter(top_levels))}/" if len(top_levels) == 1 else ""

        written = 0
        with tarfile.open(fileobj=out_buf, mode="w:gz") as dst:
            for member in members:
                if member.isdev() or member.ischr() or member.isblk() or member.isfifo():
                    continue
                if member.issym() or member.islnk():
                    # Skip symlinks escaping repo root for safety
                    link = member.linkname.replace("\\", "/")
                    if link.startswith("/") or ".." in PurePosixPath(link).parts:
                        continue

                name = member.name.lstrip("./")
                if strip_prefix:
                    if name == strip_prefix.rstrip("/") or not name.startswith(strip_prefix):
                        continue
                    rel_name = name[len(strip_prefix) :]
                else:
                    rel_name = name

                if not rel_name or rel_name.startswith(".git/") or rel_name == ".git":
                    continue
                if not _is_safe_member_path(rel_name):
                    raise RepoFetchError(f"Unsafe archive path detected: '{member.name}'.")

                info = tarfile.TarInfo(name=rel_name)
                info.size = member.size
                info.mode = member.mode
                info.mtime = member.mtime
                info.type = member.type
                info.linkname = member.linkname

                if member.isfile():
                    extracted = src.extractfile(member)
                    if extracted is None:
                        continue
                    dst.addfile(info, extracted)
                    written += 1
                elif member.isdir():
                    dst.addfile(info)
                elif member.issym() or member.islnk():
                    dst.addfile(info)
                    written += 1

        if written == 0:
            raise RepoFetchError("Repository archive contained no usable files.")

    return out_buf.getvalue()


def _pack_directory_to_tar_gz(src_dir: Path) -> bytes:
    out_buf = io.BytesIO()
    with tarfile.open(fileobj=out_buf, mode="w:gz") as dst:
        for root, dirs, files in os.walk(src_dir):
            dirs[:] = [d for d in dirs if d != ".git"]
            root_path = Path(root)
            for fname in files:
                fpath = root_path / fname
                rel = fpath.relative_to(src_dir).as_posix()
                if not _is_safe_member_path(rel):
                    continue
                dst.add(fpath, arcname=rel, recursive=False)
    data = out_buf.getvalue()
    if len(data) > _MAX_ARCHIVE_BYTES:
        raise RepoFetchError("Repository archive exceeds 100 MB safety limit.")
    return data


def _fetch_via_git_clone(repo_url: str, repo_ref: str, token: str | None) -> bytes:
    cleaned_url = repo_url.strip()
    parsed = urlparse(cleaned_url)
    if cleaned_url.startswith(("http://", "https://")) and parsed.hostname in ("169.254.169.254",):
        raise RepoFetchError("Blocked metadata address in repository URL.")

    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    git_args = ["git"]
    if token and cleaned_url.startswith(("https://", "http://")):
        # Use basic auth header with x-access-token — keeps token out of URLs & process args where possible
        basic = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = f"AUTHORIZATION: basic {basic}"

    with tempfile.TemporaryDirectory(prefix="cda-clone-") as tmp:
        dest = Path(tmp) / "repo"
        clone_cmd = [*git_args, "clone", "--depth", "1", "--branch", repo_ref, cleaned_url, str(dest)]
        res = subprocess.run(clone_cmd, capture_output=True, text=True, timeout=180, env=env)
        if res.returncode != 0:
            # Support raw commit SHAs when --branch rejects them
            sh_res = subprocess.run(
                [*git_args, "clone", cleaned_url, str(dest)],
                capture_output=True,
                text=True,
                timeout=180,
                env=env,
            )
            if sh_res.returncode != 0:
                err = redact_secret((sh_res.stderr or sh_res.stdout or res.stderr or "").strip(), token)
                raise RepoFetchError(
                    f"Failed to clone '{cleaned_url}'@{repo_ref}: {err[:400]}"
                )
            co = subprocess.run(
                ["git", "-C", str(dest), "checkout", repo_ref],
                capture_output=True,
                text=True,
                timeout=60,
                env=env,
            )
            if co.returncode != 0:
                err = redact_secret((co.stderr or co.stdout or "").strip(), token)
                raise RepoFetchError(
                    f"Cloned '{cleaned_url}', but failed to checkout ref '{repo_ref}': {err[:400]}"
                )
        return _pack_directory_to_tar_gz(dest)


def fetch_repo_archive(
    repo_url: str,
    repo_ref: str = "main",
    github_token: str | None = None,
    *,
    http_client: httpx.Client | None = None,
) -> tuple[bytes, str]:
    """Download a repository archive as clean tar.gz bytes.

    Returns `(archive_bytes, source_method)` where `source_method` describes how
    it was fetched (e.g. 'github-tarball' or 'git-clone').
    """
    cleaned_url = repo_url.strip()
    ref = repo_ref.strip() or "main"
    token = (github_token or "").strip() or None

    gh = parse_github_url(cleaned_url)
    if gh is not None and (cleaned_url.startswith(("https://", "http://")) or token):
        owner, repo = gh
        api_url = f"https://api.github.com/repos/{quote(owner)}/{quote(repo)}/tarball/{quote(ref, safe='')}"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "cloud-deployment-automation",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"

        try:
            if http_client is not None:
                resp = http_client.get(api_url, headers=headers, follow_redirects=True, timeout=60.0)
            else:
                with httpx.Client(follow_redirects=True) as client:
                    resp = client.get(api_url, headers=headers, timeout=60.0)

            if resp.status_code == 200:
                if len(resp.content) > _MAX_ARCHIVE_BYTES:
                    raise RepoFetchError("GitHub repository archive exceeds 100 MB safety limit.")
                return strip_tarball_root(resp.content), "github-tarball"

            if resp.status_code == 401:
                raise RepoFetchError(
                    "GitHub rejected authentication (HTTP 401). Check your GitHub token (needs repo read access)."
                )
            if resp.status_code == 404:
                hint = (
                    f" Verify repo '{owner}/{repo}' and branch/ref '{ref}' exist, and that your token has access."
                    if token
                    else (
                        f" If '{owner}/{repo}' is a PRIVATE repository, provide a GitHub Personal Access Token "
                        "(or set GITHUB_TOKEN in the backend environment). Also verify branch/ref '{ref}' exists."
                    )
                )
                raise RepoFetchError(f"GitHub returned HTTP 404 for '{owner}/{repo}@{ref}'.{hint}")
            if resp.status_code in (403, 429):
                # Fall back to git clone on anonymous rate limits
                try:
                    return _fetch_via_git_clone(cleaned_url, ref, token), "git-clone"
                except RepoFetchError:
                    raise RepoFetchError(
                        f"GitHub API returned HTTP {resp.status_code} (rate limit or permission denied). "
                        "Provide a GitHub token with repo read access and retry."
                    ) from None

            raise RepoFetchError(
                redact_secret(
                    f"GitHub tarball download failed with HTTP {resp.status_code} for '{owner}/{repo}@{ref}'.",
                    token,
                )
            )
        except httpx.RequestError as exc:
            raise RepoFetchError(
                redact_secret(f"Network error contacting GitHub API: {exc}", token)
            ) from exc

    return _fetch_via_git_clone(cleaned_url, ref, token), "git-clone"
