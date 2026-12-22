import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import {
  api,
  type Deployment,
  type DeploymentEvent,
  type DeploymentHealthCheckResponse,
  type DeploymentLogsResponse,
  type DeploymentStatus,
  type FirewallRule,
  type LambdaInvocation,
  type ProvidersStatusResponse,
} from "../api/client";

const STAGE_ORDER: DeploymentStatus[] = [
  "pending",
  "planning",
  "awaiting_approval",
  "provisioning",
  "configuring",
  "health_checking",
  "succeeded",
];

const MAX_LOG_EXCERPT_CHARS = 8000;

function statusBadgeClass(status: DeploymentStatus | string): string {
  if (status === "succeeded" || status === "verified") return "badge badge-ok";
  if (status === "failed" || status === "applied_mismatch") return "badge badge-err";
  if (status === "pending") return "badge badge-neutral";
  return "badge badge-warn";
}

const ACTIVE_STATES: Set<DeploymentStatus> = new Set([
  "planning",
  "awaiting_approval",
  "provisioning",
  "configuring",
  "health_checking",
]);

export function DeploymentDetailPage() {
  const { id } = useParams();
  const location = useLocation();
  const initialToken =
    (location.state as { githubToken?: string } | null)?.githubToken ?? "";
  const [deployment, setDeployment] = useState<Deployment | null>(null);
  const [events, setEvents] = useState<DeploymentEvent[]>([]);
  const [logs, setLogs] = useState<DeploymentLogsResponse | null>(null);
  const [rules, setRules] = useState<FirewallRule[]>([]);
  const [invocations, setInvocations] = useState<LambdaInvocation[]>([]);
  const [providers, setProviders] = useState<ProvidersStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [githubToken, setGithubToken] = useState(initialToken);
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [triggering, setTriggering] = useState(false);
  const [showDestroyConfirm, setShowDestroyConfirm] = useState(false);
  const [destroyChecked, setDestroyChecked] = useState(false);
  const [destroying, setDestroying] = useState(false);
  const [healthCheck, setHealthCheck] =
    useState<DeploymentHealthCheckResponse | null>(null);
  const [checkingHealth, setCheckingHealth] = useState(false);

  const loadDetail = useCallback(async (opts?: { silent?: boolean }) => {
    if (!id) return;
    if (!opts?.silent) setLoading(true);
    setError(null);
    try {
      const [dep, evList, logResp, fwList, prov, invList] = await Promise.all([
        api.getDeployment(id),
        api.getDeploymentEvents(id),
        api.getDeploymentLogs(id),
        api.listFirewallRules(id),
        api.getProvidersStatus().catch(() => null),
        api.listLambdaInvocations(id).catch(() => [] as LambdaInvocation[]),
      ]);
      setDeployment(dep);
      setEvents(evList);
      setLogs(logResp);
      setRules(fwList);
      setProviders(prov);
      setInvocations(invList);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load deployment."
      );
    } finally {
      if (!opts?.silent) setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void loadDetail();
  }, [loadDetail]);

  // Auto-poll while the build/deploy pipeline is actively running
  useEffect(() => {
    if (!deployment || !ACTIVE_STATES.has(deployment.status)) return;
    const timer = window.setInterval(() => {
      void loadDetail({ silent: true });
    }, 2500);
    return () => window.clearInterval(timer);
  }, [deployment, loadDetail]);

  async function handleHealthCheck() {
    if (!deployment) return;
    setCheckingHealth(true);
    setActionError(null);
    try {
      const res = await api.checkDeploymentHealth(deployment.id);
      setHealthCheck(res);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to run health check."
      );
    } finally {
      setCheckingHealth(false);
    }
  }

  async function handleTrigger() {
    if (!deployment) return;
    setTriggering(true);
    setActionError(null);
    setActionMessage(null);
    try {
      const options = {
        approval_required: false,
        ...(githubToken.trim() ? { github_token: githubToken.trim() } : {}),
      };
      const res = await api.triggerDeployment(deployment.id, options);
      // Clear transient token immediately from component memory after dispatch
      setGithubToken("");
      if (res.mode === "virtualbox_direct") {
        setActionMessage(
          res.message ??
            "Build & deploy started on Ubuntu-Dev. Watching live status automatically..."
        );
      } else {
        setActionMessage(
          `Triggered Jenkins build (auto-build & deploy, no approval prompt)${
            res.queue_url ? ` — queue: ${res.queue_url}` : ""
          }.`
        );
      }
      await loadDetail({ silent: true });
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to trigger build & deploy."
      );
    } finally {
      setTriggering(false);
    }
  }

  async function handleConfirmDestroy() {
    if (!deployment || !destroyChecked) return;
    setDestroying(true);
    setActionError(null);
    setActionMessage(null);
    try {
      const res = await api.destroyDeployment(deployment.id, true);
      if (res.destroyed) {
        setActionMessage(
          `Destroyed app '${res.app_id ?? deployment.app_name}' on Ubuntu-Dev` +
            `${res.freed_port ? ` (freed port ${res.freed_port})` : ""}. Other running apps were untouched.`
        );
      } else {
        setActionMessage(
          `Triggered Jenkins DESTROY build (approval gate required in Jenkins)${
            res.queue_url ? ` — queue: ${res.queue_url}` : ""
          }.`
        );
      }
      setShowDestroyConfirm(false);
      setDestroyChecked(false);
      await loadDetail({ silent: true });
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to trigger destroy."
      );
    } finally {
      setDestroying(false);
    }
  }

  if (loading) {
    return (
      <section>
        <p className="muted">Loading deployment details...</p>
      </section>
    );
  }

  if (error || !deployment) {
    return (
      <section>
        <header className="page-header">
          <h2>Deployment Detail</h2>
        </header>
        <div className="banner banner-err">
          {error ?? "Deployment not found."}
        </div>
        <Link to="/history" className="btn">
          Back to History
        </Link>
      </section>
    );
  }

  const isVboxPrivate =
    deployment.target === "private" &&
    providers?.private.kind === "virtualbox";
  const targetConfigured =
    deployment.target === "aws"
      ? Boolean(providers?.aws.configured)
      : Boolean(providers?.private.configured);
  const jenkinsConfigured = Boolean(providers?.jenkins.configured);
  const canTrigger = isVboxPrivate
    ? targetConfigured && deployment.status === "pending"
    : targetConfigured && jenkinsConfigured;
  const canDestroy = isVboxPrivate
    ? targetConfigured && deployment.config?.destroyed !== true
    : targetConfigured && jenkinsConfigured;
  const detectedStack =
    typeof deployment.config?.detected_stack === "string"
      ? deployment.config.detected_stack
      : null;
  const assignedHostPort =
    typeof deployment.config?.host_port === "number" ||
    typeof deployment.config?.host_port === "string"
      ? deployment.config.host_port
      : null;

  const jenkinsAuthMissing =
    !isVboxPrivate && providers?.jenkins.auth_configured === false;
  const currentStageIdx = STAGE_ORDER.indexOf(deployment.status);
  const rawLogs = logs?.logs ?? "";
  const logExcerpt =
    rawLogs.length > MAX_LOG_EXCERPT_CHARS
      ? `... (truncated, showing last ${MAX_LOG_EXCERPT_CHARS} chars) ...\n${rawLogs.slice(-MAX_LOG_EXCERPT_CHARS)}`
      : rawLogs;

  return (
    <section>
      <header className="page-header">
        <div>
          <h2>{deployment.app_name}</h2>
          <p className="mono">{deployment.id}</p>
        </div>
        <div className="actions-row">
          <button
            type="button"
            className="btn"
            onClick={() => void loadDetail()}
          >
            Refresh
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void handleTrigger()}
            disabled={!canTrigger || triggering}
            title={
              canTrigger
                ? "Build and deploy the submitted repository automatically (no manual Jenkins approval prompt)"
                : isVboxPrivate
                  ? "Available when deployment is in pending state and Ubuntu-Dev is configured"
                  : "Requires both Jenkins and target provider to be configured"
            }
          >
            {triggering
              ? "Starting..."
              : isVboxPrivate
                ? "Build & Deploy"
                : "Build & Deploy (Jenkins)"}
          </button>
          <Link
            to={`/firewall?deployment=${deployment.id}`}
            className="btn"
          >
            Manage Firewall ({rules.length})
          </Link>
          <button
            type="button"
            className="btn btn-danger"
            disabled={!canDestroy}
            onClick={() => {
              setShowDestroyConfirm((prev) => !prev);
              setDestroyChecked(false);
            }}
            title={
              canDestroy
                ? "Open destroy confirmation panel"
                : "Requires target provider to be configured"
            }
          >
            Destroy
          </button>
        </div>
      </header>

      {deployment.resource_endpoint && (
        <div className="card" style={{ borderColor: "var(--accent, #2563eb)" }}>
          <div
            className="actions-row"
            style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap" }}
          >
            <div>
              <h3 style={{ margin: "0 0 0.25rem 0" }}>Live Deployed App</h3>
              <div className="actions-row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
                <a
                  href={deployment.resource_endpoint}
                  target="_blank"
                  rel="noreferrer"
                  className="mono"
                  style={{ fontSize: "1rem", fontWeight: 600 }}
                >
                  {deployment.resource_endpoint}
                </a>
                {detectedStack && (
                  <span className="badge badge-ok">{detectedStack}</span>
                )}
                {assignedHostPort !== null && (
                  <span className="badge badge-info">port {assignedHostPort}</span>
                )}
              </div>
            </div>
            <a
              href={deployment.resource_endpoint}
              target="_blank"
              rel="noreferrer"
              className="btn btn-primary"
            >
              Open Live App ↗
            </a>
          </div>
        </div>
      )}

      {isVboxPrivate && deployment.status === "pending" && (
        <div className="card">
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="detail-github-token">
              Private Repo Access — Optional GitHub Token (sent once, never saved)
            </label>
            <input
              id="detail-github-token"
              type="password"
              autoComplete="off"
              value={githubToken}
              onChange={(e) => setGithubToken(e.target.value)}
              placeholder={
                providers?.github_token_configured
                  ? "Server GITHUB_TOKEN env var is set (leave blank to reuse)"
                  : "Leave blank for public repos, or paste ghp_... / fine-grained PAT for private repos"
              }
            />
          </div>
        </div>
      )}

      {jenkinsAuthMissing && (
        <div className="banner banner-warn">
          <strong>Jenkins API token missing in backend process:</strong>{" "}
          {providers?.jenkins.reason ??
            "Restart the backend in a shell where JENKINS_API_TOKEN is set before triggering builds."}
        </div>
      )}

      {actionMessage && <div className="banner banner-info">{actionMessage}</div>}
      {actionError && <div className="banner banner-err">{actionError}</div>}

      {showDestroyConfirm && (
        <div className="banner banner-err">
          <div>
            <strong>Confirm Destroy ({deployment.target}):</strong> This will
            trigger the Jenkins pipeline in <code className="mono">DESTROY_MODE</code>{" "}
            and still require a separate approval gate inside Jenkins before
            running <code className="mono">terraform apply -destroy</code>.
          </div>
          <label
            style={{
              display: "flex",
              gap: "0.5rem",
              alignItems: "center",
              marginTop: "0.55rem",
              cursor: "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={destroyChecked}
              onChange={(e) => setDestroyChecked(e.target.checked)}
            />
            I confirm requesting destruction of deployment{" "}
            <code className="mono">{deployment.id.slice(0, 8)}</code>.
          </label>
          <div className="actions-row" style={{ marginTop: "0.6rem" }}>
            <button
              type="button"
              className="btn btn-danger"
              disabled={!destroyChecked || destroying}
              onClick={() => void handleConfirmDestroy()}
            >
              {destroying ? "Requesting..." : "Confirm Destroy"}
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setShowDestroyConfirm(false);
                setDestroyChecked(false);
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      <div className="card">
        <h3>Pipeline Stages</h3>
        <div className="actions-row" style={{ flexWrap: "wrap", gap: "0.45rem" }}>
          {STAGE_ORDER.map((stage, idx) => {
            const isFailed = deployment.status === "failed";
            const isCurrent = deployment.status === stage;
            const isDone =
              !isFailed &&
              currentStageIdx >= 0 &&
              (idx < currentStageIdx || deployment.status === "succeeded");
            const badgeCls = isFailed
              ? "badge badge-neutral"
              : isDone
                ? "badge badge-ok"
                : isCurrent
                  ? "badge badge-warn"
                  : "badge badge-neutral";
            return (
              <span key={stage} className={badgeCls}>
                {isDone ? "✓ " : isCurrent ? "● " : ""}
                {stage}
              </span>
            );
          })}
          {deployment.status === "failed" && (
            <span className="badge badge-err">✕ failed</span>
          )}
        </div>
      </div>

      <div className="card">
        <div className="actions-row" style={{ justifyContent: "space-between", marginBottom: "0.5rem" }}>
          <h3 style={{ margin: 0 }}>Application Health Check</h3>
          <button
            type="button"
            className="btn btn-sm"
            disabled={checkingHealth}
            onClick={() => void handleHealthCheck()}
          >
            {checkingHealth ? "Checking..." : "Run Health Check"}
          </button>
        </div>
        {!healthCheck ? (
          <p className="muted" style={{ marginBottom: 0 }}>
            Click <strong>Run Health Check</strong> to probe this deployment&apos;s{" "}
            <code className="mono">/health</code> endpoint safely from the backend.
          </p>
        ) : (
          <div className={healthCheck.reachable ? "banner banner-info" : "banner banner-warn"} style={{ marginBottom: 0 }}>
            <strong>{healthCheck.reachable ? "Healthy:" : "Unreachable:"}</strong>{" "}
            {healthCheck.message}
            {healthCheck.body !== null && healthCheck.body !== undefined && (
              <pre className="code-box" style={{ marginTop: "0.5rem" }}>
                {typeof healthCheck.body === "string"
                  ? healthCheck.body
                  : JSON.stringify(healthCheck.body, null, 2)}
              </pre>
            )}
          </div>
        )}
      </div>

      <div className="card">
        <h3>Deployment Metadata</h3>
        <dl className="kv-grid">
          <dt>Status</dt>
          <dd>
            <span className={statusBadgeClass(deployment.status)}>
              {deployment.status}
            </span>
          </dd>
          <dt>Target</dt>
          <dd>
            <span className="badge badge-info">{deployment.target}</span>
          </dd>
          <dt>Repository</dt>
          <dd className="mono">
            {deployment.repo_url} @{deployment.repo_ref}
          </dd>
          <dt>Jenkins Build</dt>
          <dd>
            {deployment.jenkins_build_number !== null ? (
              deployment.jenkins_build_url ? (
                <a
                  href={deployment.jenkins_build_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  #{deployment.jenkins_build_number} ({deployment.jenkins_build_url})
                </a>
              ) : (
                `#${deployment.jenkins_build_number}`
              )
            ) : (
              <span className="muted">Not yet triggered</span>
            )}
          </dd>
          <dt>Resource ID</dt>
          <dd className={deployment.resource_id ? "mono" : "muted"}>
            {deployment.resource_id ?? "Not yet provisioned"}
          </dd>
          <dt>Resource Endpoint</dt>
          <dd className={deployment.resource_endpoint ? "mono" : "muted"}>
            {deployment.resource_endpoint ? (
              <a
                href={deployment.resource_endpoint}
                target="_blank"
                rel="noreferrer"
              >
                {deployment.resource_endpoint}
              </a>
            ) : (
              "Not yet provisioned"
            )}
          </dd>
          <dt>Created</dt>
          <dd>{new Date(deployment.created_at).toLocaleString()}</dd>
          <dt>Updated</dt>
          <dd>{new Date(deployment.updated_at).toLocaleString()}</dd>
        </dl>

        <pre className="code-box">
          {JSON.stringify(deployment.config, null, 2)}
        </pre>
      </div>

      <div className="card">
        <h3>Firewall Rules ({rules.length})</h3>
        {rules.length === 0 ? (
          <p className="muted">
            No firewall rules defined yet.{" "}
            <Link to={`/firewall?deployment=${deployment.id}`}>
              Add rules in Firewall Manager
            </Link>
            .
          </p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Direction</th>
                  <th>Action</th>
                  <th>Protocol</th>
                  <th>Ports</th>
                  <th>CIDR</th>
                  <th>State</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((r) => (
                  <tr key={r.id}>
                    <td>{r.direction}</td>
                    <td>{r.action}</td>
                    <td className="mono">{r.protocol}</td>
                    <td className="mono">
                      {r.port_start === null
                        ? "all"
                        : r.port_start === r.port_end
                          ? r.port_start
                          : `${r.port_start}-${r.port_end}`}
                    </td>
                    <td className="mono">{r.source_cidr}</td>
                    <td>
                      <span className={statusBadgeClass(r.applied_state)}>
                        {r.applied_state}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {(deployment.target === "aws" || invocations.length > 0) && (
        <div className="card">
          <h3>Lambda Invocations ({invocations.length})</h3>
          {invocations.length === 0 ? (
            <p className="muted" style={{ marginBottom: 0 }}>
              No Lambda invocations recorded for this deployment yet.
            </p>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Function</th>
                    <th>Status</th>
                    <th>Message</th>
                    <th>Invoked</th>
                  </tr>
                </thead>
                <tbody>
                  {invocations.map((inv) => (
                    <tr key={inv.id}>
                      <td className="mono">{inv.function_name}</td>
                      <td>
                        <span className={statusBadgeClass(inv.status)}>
                          {inv.status}
                        </span>
                      </td>
                      <td className="muted">
                        {inv.error_message ??
                          String(inv.payload?.message ?? "—")}
                      </td>
                      <td className="muted">
                        {new Date(inv.invoked_at).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      <div className="card">
        <h3>Pipeline Logs (Safe Excerpt)</h3>
        <p className="muted">{logs?.message ?? "No logs available."}</p>
        {logExcerpt && <pre className="code-box">{logExcerpt}</pre>}
      </div>

      <div className="card">
        <h3>Audit Events ({events.length})</h3>
        {events.length === 0 ? (
          <p className="muted">No audit events recorded.</p>
        ) : (
          <ul className="event-list">
            {events.map((ev) => (
              <li key={ev.id} className="event-item">
                <div className="event-meta">
                  <strong className="mono">{ev.event_type}</strong> &middot;{" "}
                  {new Date(ev.created_at).toLocaleString()}
                </div>
                <div>{ev.message}</div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
