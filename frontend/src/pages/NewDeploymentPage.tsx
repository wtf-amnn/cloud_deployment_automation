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

  // Private-specific config
  const [vmCores, setVmCores] = useState("2");
  const [vmMemoryMb, setVmMemoryMb] = useState("2048");

  // AWS-specific config
  const [awsRegion, setAwsRegion] = useState("us-east-1");
  const [instanceType, setInstanceType] = useState("t3.micro");

  const [planResult, setPlanResult] = useState<DeploymentPlanResponse | null>(
    null
  );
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

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const created = await api.createDeployment(buildPayload());
      navigate(`/deployments/${created.id}`);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to create deployment."
      );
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
            Creates a persistent deployment record in SQLite. Provisioning runs
            separately when you click <strong>Trigger Jenkins Build</strong>{" "}
            on the deployment detail page (and pauses at Jenkins approval).
          </p>
        </div>
      </header>

      <div className="banner banner-info">
        <strong>No secrets here:</strong> Cloud and hypervisor credentials live
        only in Jenkins. The backend rejects secret-like config keys.
      </div>

      {target === "private" && !providers?.private.configured && (
        <div className="banner banner-warn">
          <strong>Private: not configured.</strong>{" "}
          {providers?.private.reason ??
            "No Proxmox VE or libvirt/KVM host is configured on this machine. Saving creates a SQLite record only."}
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

      <form className="card" onSubmit={(e) => void handleSubmit(e)}>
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
            <label htmlFor="app-port">App Port</label>
            <input
              id="app-port"
              type="number"
              min={1}
              max={65535}
              value={appPort}
              onChange={(e) => setAppPort(e.target.value)}
              required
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
            {submitting ? "Creating..." : "Create Deployment"}
          </button>
        </div>
      </form>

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
