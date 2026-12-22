import { type FormEvent, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  api,
  type DeploymentCreateInput,
  type DeploymentPlanResponse,
  type ProvidersStatusResponse,
  type TargetType,
} from "../api/client";

export function NewDeploymentPage() {
  const navigate = useNavigate();

  const [providers, setProviders] = useState<ProvidersStatusResponse | null>(null);
  const [appName, setAppName] = useState("");
  const [repoUrl, setRepoUrl] = useState("");
  const [repoRef, setRepoRef] = useState("main");
  const [target, setTarget] = useState<TargetType>("private");
  const [exposure, setExposure] = useState<"internal" | "public">("internal");
  const [appPort, setAppPort] = useState("8080");
  const [githubToken, setGithubToken] = useState("");

  // Private-specific config
  const [vmCores, setVmCores] = useState("2");
  const [vmMemoryMb, setVmMemoryMb] = useState("2048");

  // AWS-specific config
  const [awsRegion, setAwsRegion] = useState("us-east-1");
  const [instanceType, setInstanceType] = useState("t3.micro");

  const [planResult, setPlanResult] = useState<DeploymentPlanResponse | null>(
    null
  );
  const [reviewing, setReviewing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [planning, setPlanning] = useState(false);

  useEffect(() => {
    void api
      .getProvidersStatus()
      .then((status) => {
        setProviders(status);
        if (status.aws.region) setAwsRegion(status.aws.region);
      })
      .catch(() => setProviders(null));
  }, []);

  function buildPayload(): DeploymentCreateInput {
    const portNum = Number(appPort);
    const config: Record<string, unknown> = {
      app_port: Number.isFinite(portNum) && portNum > 0 ? portNum : 8080,
      exposure,
    };
    if (target === "private") {
      config.vm_cores = Number(vmCores) || 2;
      config.vm_memory_mb = Number(vmMemoryMb) || 2048;
    } else {
      config.aws_region = awsRegion.trim() || "us-east-1";
      config.instance_type = instanceType.trim() || "t3.micro";
    }
    return {
      app_name: appName.trim(),
      repo_url: repoUrl.trim(),
      repo_ref: repoRef.trim() || "main",
      target,
      config,
    };
  }

  async function handlePreviewPlan() {
    setError(null);
    setPlanResult(null);
    setPlanning(true);
    try {
      const result = await api.planDeployment(buildPayload());
      setPlanResult(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to validate plan.");
    } finally {
      setPlanning(false);
    }
  }

  function handleOpenReview(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (!appName.trim() || !repoUrl.trim()) {
      setError("Application name and Git repository URL are required.");
      return;
    }
    setReviewing(true);
  }

  async function handleConfirmCreate() {
    setError(null);
    setSubmitting(true);
    try {
      const created = await api.createDeployment(buildPayload());
      navigate(`/deployments/${created.id}`, {
        state: githubToken.trim() ? { githubToken: githubToken.trim() } : undefined,
      });
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to create deployment."
      );
      setReviewing(false);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section>
      <header className="page-header">
        <div>
          <h2>New Deployment</h2>
          <p>
            Deploy any public or private GitHub repository (Dockerfile,
            docker-compose, React/Vite/SPA, Node.js, Python, or full-stack{" "}
            <code className="mono">frontend/+backend/</code>). Builds and
            deploys automatically with no Jenkins console approval prompt.
          </p>
        </div>
      </header>

      <div className="banner banner-info">
        <strong>Multi-app &amp; no stored secrets:</strong> On{" "}
        <strong>Ubuntu-Dev</strong>, each deployed app gets its own isolated
        Docker container(s) and free localhost port (
        <code className="mono">8100–8999</code>) so multiple apps run side by
        side. Optional GitHub tokens are passed only in memory at trigger time
        and are never saved to SQLite.
      </div>

      {target === "private" && !providers?.private.configured && (
        <div className="banner banner-warn">
          <strong>Private: not configured.</strong>{" "}
          {providers?.private.reason ??
            "No Proxmox VE or libvirt/KVM host is configured on this machine. Saving creates a SQLite record only."}
        </div>
      )}

      {target === "aws" && (
        <div className="banner banner-warn">
          <strong>AWS Cost Warning:</strong> Deploying to AWS provisions real,
          potentially billable resources (EC2{" "}
          <code className="mono">{instanceType || "t3.micro"}</code>, encrypted
          EBS volume, DynamoDB, and Lambda). Saving this record does{" "}
          <em>not</em> incur charges — billable resources are created only after
          you trigger Jenkins and approve the Terraform plan. Destroy test
          resources after your demo.
        </div>
      )}

      {target === "aws" && !providers?.aws.configured && (
        <div className="banner banner-warn">
          <strong>AWS: not configured.</strong>{" "}
          {providers?.aws.reason ??
            "No IAM credentials or AWS_PROFILE set on the backend. See docs/setup-aws.md."}
        </div>
      )}

      {error && <div className="banner banner-err">{error}</div>}

      <form className="card" onSubmit={handleOpenReview}>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="app-name">Application Name</label>
            <input
              id="app-name"
              type="text"
              value={appName}
              onChange={(e) => setAppName(e.target.value)}
              placeholder="sample-app"
              required
            />
          </div>

          <div className="field">
            <label htmlFor="target">Deployment Target</label>
            <select
              id="target"
              value={target}
              onChange={(e) => {
                setTarget(e.target.value as TargetType);
                setPlanResult(null);
              }}
            >
              <option value="private">Private Hypervisor VM</option>
              <option value="aws">AWS EC2 Instance</option>
            </select>
          </div>

          <div className="field">
            <label htmlFor="exposure">Application Exposure</label>
            <select
              id="exposure"
              value={exposure}
              onChange={(e) =>
                setExposure(e.target.value as "internal" | "public")
              }
            >
              <option value="internal">internal (restricted to SSH_ADMIN_CIDR)</option>
              <option value="public">public (app port open to 0.0.0.0/0)</option>
            </select>
          </div>
        </div>

        <div className="form-grid">
          <div className="field">
            <label htmlFor="repo-url">Git Repository URL</label>
            <input
              id="repo-url"
              type="text"
              value={repoUrl}
              onChange={(e) => setRepoUrl(e.target.value)}
              placeholder="https://github.com/example/sample-app.git"
              required
            />
          </div>

          <div className="field">
            <label htmlFor="repo-ref">Branch / Tag / Commit</label>
            <input
              id="repo-ref"
              type="text"
              value={repoRef}
              onChange={(e) => setRepoRef(e.target.value)}
              placeholder="main"
              required
            />
          </div>

          <div className="field">
            <label htmlFor="app-port">Preferred App Port</label>
            <input
              id="app-port"
              type="number"
              min={1}
              max={65535}
              value={appPort}
              onChange={(e) => setAppPort(e.target.value)}
              required
            />
            <span className="muted" style={{ fontSize: "0.75rem" }}>
              Auto-assigned (8100–8999) on Ubuntu-Dev if reserved or already used.
            </span>
          </div>
        </div>

        <div className="form-grid">
          <div className="field">
            <label htmlFor="github-token">
              GitHub Token (optional — private repos only, never saved)
            </label>
            <input
              id="github-token"
              type="password"
              autoComplete="off"
              value={githubToken}
              onChange={(e) => setGithubToken(e.target.value)}
              placeholder={
                providers?.github_token_configured
                  ? "Server GITHUB_TOKEN env var is set (leave blank to reuse)"
                  : "ghp_... or fine-grained PAT with Contents read access"
              }
            />
          </div>
        </div>

        {target === "private" ? (
          <div className="form-grid">
            <div className="field">
              <label htmlFor="vm-cores">VM CPU Cores</label>
              <input
                id="vm-cores"
                type="number"
                min={1}
                max={16}
                value={vmCores}
                onChange={(e) => setVmCores(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="vm-memory">VM Memory (MB)</label>
              <input
                id="vm-memory"
                type="number"
                min={512}
                max={32768}
                step={256}
                value={vmMemoryMb}
                onChange={(e) => setVmMemoryMb(e.target.value)}
              />
            </div>
          </div>
        ) : (
          <div className="form-grid">
            <div className="field">
              <label htmlFor="aws-region">AWS Region</label>
              <input
                id="aws-region"
                type="text"
                value={awsRegion}
                onChange={(e) => setAwsRegion(e.target.value)}
                placeholder="us-east-1"
              />
            </div>
            <div className="field">
              <label htmlFor="instance-type">EC2 Instance Type</label>
              <input
                id="instance-type"
                type="text"
                value={instanceType}
                onChange={(e) => setInstanceType(e.target.value)}
                placeholder="t3.micro"
              />
            </div>
          </div>
        )}

        <div className="actions-row" style={{ marginTop: "0.75rem" }}>
          <button
            type="button"
            className="btn"
            onClick={() => void handlePreviewPlan()}
            disabled={planning || submitting}
          >
            {planning ? "Validating..." : "Validate Plan (Dry Run)"}
          </button>
          <button
            type="submit"
            className="btn btn-primary"
            disabled={submitting || planning}
          >
            Review Deployment
          </button>
        </div>
      </form>

      {reviewing && (
        <div className="card">
          <h3>Review Deployment Before Creating</h3>
          <dl className="kv-grid">
            <dt>Application</dt>
            <dd className="mono">{appName.trim()}</dd>
            <dt>Target</dt>
            <dd>
              <span className="badge badge-info">{target}</span>
            </dd>
            <dt>Repository</dt>
            <dd className="mono">
              {repoUrl.trim()} @{repoRef.trim() || "main"}
            </dd>
            <dt>Exposure</dt>
            <dd className="mono">{exposure}</dd>
            <dt>App Port</dt>
            <dd className="mono">{appPort}</dd>
            {target === "private" ? (
              <>
                <dt>VM Sizing</dt>
                <dd className="mono">
                  {vmCores} vCPU / {vmMemoryMb} MB RAM
                </dd>
              </>
            ) : (
              <>
                <dt>AWS Region / Type</dt>
                <dd className="mono">
                  {awsRegion} / {instanceType}
                </dd>
              </>
            )}
          </dl>
          {target === "aws" && (
            <div className="banner banner-warn">
              <strong>Reminder:</strong> AWS deployments may incur charges once
              triggered and approved in Jenkins.
            </div>
          )}
          <div className="actions-row" style={{ marginTop: "0.75rem" }}>
            <button
              type="button"
              className="btn btn-primary"
              disabled={submitting}
              onClick={() => void handleConfirmCreate()}
            >
              {submitting ? "Creating..." : "Confirm & Create Deployment"}
            </button>
            <button
              type="button"
              className="btn"
              disabled={submitting}
              onClick={() => setReviewing(false)}
            >
              Back to Edit
            </button>
          </div>
        </div>
      )}

      {planResult && (
        <div className="card">
          <h3>Dry-Run Plan Response (Not Executed)</h3>
          <p className="muted">{planResult.message}</p>
          <ol>
            {planResult.estimated_steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
          <pre className="code-box">
            {JSON.stringify(planResult.validated_request, null, 2)}
          </pre>
        </div>
      )}
    </section>
  );
}
