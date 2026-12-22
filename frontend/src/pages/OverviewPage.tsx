import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  api,
  type Connection,
  type ConnectionTestResponse,
  type Deployment,
  type DeploymentStatus,
  type LambdaInvocation,
  type ProvidersStatusResponse,
} from "../api/client";

function statusBadgeClass(status: DeploymentStatus | string): string {
  if (status === "succeeded") return "badge badge-ok";
  if (status === "failed") return "badge badge-err";
  if (status === "pending") return "badge badge-neutral";
  return "badge badge-warn";
}

export function OverviewPage() {
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [providers, setProviders] = useState<ProvidersStatusResponse | null>(null);
  const [invocations, setInvocations] = useState<LambdaInvocation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Connection live test state
  const [testingConnId, setTestingConnId] = useState<string | null>(null);
  const [connTestResults, setConnTestResults] = useState<
    Record<string, ConnectionTestResponse>
  >({});
  const [connError, setConnError] = useState<string | null>(null);
  const [creatingTarget, setCreatingTarget] = useState<string | null>(null);

  // Manual Lambda test invocation state
  const [lambdaDepId, setLambdaDepId] = useState<string>("");
  const [lambdaStatus, setLambdaStatus] = useState("test");
  const [lambdaMessage, setLambdaMessage] = useState(
    "Manual test invocation from dashboard."
  );
  const [invoking, setInvoking] = useState(false);
  const [invokeResult, setInvokeResult] = useState<LambdaInvocation | null>(null);
  const [invokeError, setInvokeError] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [depList, connList, provStatus, invList] = await Promise.all([
        api.listDeployments(),
        api.listConnections(),
        api.getProvidersStatus(),
        api.listLambdaInvocations().catch(() => [] as LambdaInvocation[]),
      ]);
      setDeployments(depList);
      setConnections(connList);
      setProviders(provStatus);
      setInvocations(invList);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load dashboard overview."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  async function handleTestConnection(conn: Connection) {
    setTestingConnId(conn.id);
    setConnError(null);
    try {
      const res = await api.testConnection(conn.id);
      setConnTestResults((prev) => ({ ...prev, [conn.id]: res }));
      const refreshed = await api.listConnections();
      setConnections(refreshed);
    } catch (err) {
      setConnError(
        err instanceof Error ? err.message : `Failed to test ${conn.name}.`
      );
    } finally {
      setTestingConnId(null);
    }
  }

  async function handleCreateDefaultConnection(target: "private" | "aws") {
    setCreatingTarget(target);
    setConnError(null);
    try {
      const name = target === "private" ? "private-default" : "aws-default";
      const description =
        target === "private"
          ? "Default local private hypervisor connection"
          : "Default AWS EC2/Lambda connection";
      await api.createConnection({ name, target, description, config: {} });
      const refreshed = await api.listConnections();
      setConnections(refreshed);
    } catch (err) {
      setConnError(
        err instanceof Error
          ? err.message
          : `Failed to register ${target} connection.`
      );
    } finally {
      setCreatingTarget(null);
    }
  }

  async function handleInvokeLambda(event: FormEvent) {
    event.preventDefault();
    setInvoking(true);
    setInvokeError(null);
    setInvokeResult(null);
    try {
      const result = await api.invokeLambda({
        deployment_id: lambdaDepId || null,
        function_name: providers?.aws.lambda_function_name,
        payload: {
          status: lambdaStatus,
          message: lambdaMessage.trim() || "Manual test invocation from dashboard.",
        },
      });
      setInvokeResult(result);
      const refreshed = await api.listLambdaInvocations();
      setInvocations(refreshed);
    } catch (err) {
      setInvokeError(
        err instanceof Error ? err.message : "Failed to invoke Lambda function."
      );
    } finally {
      setInvoking(false);
    }
  }

  const privateCount = deployments.filter((d) => d.target === "private").length;
  const awsCount = deployments.filter((d) => d.target === "aws").length;
  const succeededCount = deployments.filter((d) => d.status === "succeeded").length;
  const failedCount = deployments.filter((d) => d.status === "failed").length;
  const recent = deployments.slice(0, 5);
  const awsConfigured = Boolean(providers?.aws.configured);
  const hasPrivateConn = connections.some((c) => c.target === "private");
  const hasAwsConn = connections.some((c) => c.target === "aws");

  return (
    <section>
      <header className="page-header">
        <div>
          <h2>Overview</h2>
          <p>
            Live deployment, provider readiness, and AWS Lambda notifier status
            from the local FastAPI backend.
          </p>
        </div>
        <div className="actions-row">
          <button
            type="button"
            className="btn"
            onClick={() => void loadOverview()}
            disabled={loading}
          >
            Refresh
          </button>
          <Link to="/deployments/new" className="btn btn-primary">
            New Deployment
          </Link>
        </div>
      </header>

      {!providers?.private.configured && (
        <div className="banner banner-warn">
          <strong>Private: not configured</strong>
          {" — "}
          {providers?.private.reason ??
            "No Proxmox VE or libvirt/KVM host is configured. See docs/setup-private-hypervisor.md."}
        </div>
      )}

      {providers && (
        <div className="card">
          <h3>Provider &amp; CI/CD Readiness</h3>
          <div className="actions-row">
            <span className={providers.private.configured ? "badge badge-ok" : "badge badge-warn"}>
              {providers.private.label}
            </span>
            <span className={providers.jenkins.configured && providers.jenkins.auth_configured !== false ? "badge badge-ok" : "badge badge-warn"}>
              {providers.jenkins.label}
            </span>
            <span className={providers.aws.configured ? "badge badge-ok" : "badge badge-warn"}>
              {providers.aws.label}
            </span>
          </div>
          {providers.jenkins.reason && providers.jenkins.auth_configured === false && (
            <p className="muted" style={{ marginTop: "0.55rem", fontSize: "0.84rem", marginBottom: 0 }}>
              {providers.jenkins.reason}
            </p>
          )}
          {!providers.aws.configured && providers.aws.reason && (
            <p className="muted" style={{ marginTop: "0.55rem", fontSize: "0.84rem", marginBottom: 0 }}>
              {providers.aws.reason}
            </p>
          )}
        </div>
      )}

      {error && <div className="banner banner-err">{error}</div>}

      <div className="stats-grid">
        <div className="stat-card">
          <div className="stat-label">Total Deployments</div>
          <div className="stat-value">{loading ? "–" : deployments.length}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Private Target</div>
          <div className="stat-value">{loading ? "–" : privateCount}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">AWS Target</div>
          <div className="stat-value">{loading ? "–" : awsCount}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Succeeded</div>
          <div className="stat-value">{loading ? "–" : succeededCount}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Failed</div>
          <div className="stat-value">{loading ? "–" : failedCount}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Connections</div>
          <div className="stat-value">{loading ? "–" : connections.length}</div>
        </div>
      </div>

      <div className="card">
        <div className="actions-row" style={{ justifyContent: "space-between", marginBottom: "0.5rem" }}>
          <h3 style={{ margin: 0 }}>Live Target Connection Status</h3>
          <div className="actions-row">
            {!hasPrivateConn && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={creatingTarget !== null}
                onClick={() => void handleCreateDefaultConnection("private")}
              >
                {creatingTarget === "private" ? "Adding..." : "Register Private Target"}
              </button>
            )}
            {!hasAwsConn && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={creatingTarget !== null}
                onClick={() => void handleCreateDefaultConnection("aws")}
              >
                {creatingTarget === "aws" ? "Adding..." : "Register AWS Target"}
              </button>
            )}
          </div>
        </div>
        {connError && <div className="banner banner-err">{connError}</div>}
        {connections.length === 0 ? (
          <p className="muted" style={{ marginBottom: 0 }}>
            No saved target connections yet. Register a private or AWS target to run live connectivity checks via{" "}
            <code className="mono">POST /api/v1/connections/&lt;id&gt;/test</code>.
          </p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Target</th>
                  <th>Status</th>
                  <th>Last Result</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {connections.map((conn) => {
                  const lastTest = connTestResults[conn.id];
                  const badgeClass =
                    conn.status === "connected"
                      ? "badge badge-ok"
                      : conn.status === "error"
                        ? "badge badge-err"
                        : "badge badge-warn";
                  return (
                    <tr key={conn.id}>
                      <td className="mono">{conn.name}</td>
                      <td>
                        <span className="badge badge-info">{conn.target}</span>
                      </td>
                      <td>
                        <span className={badgeClass}>{conn.status}</span>
                      </td>
                      <td className="muted" style={{ fontSize: "0.82rem" }}>
                        {lastTest
                          ? lastTest.message
                          : conn.last_checked_at
                            ? `Last checked ${new Date(conn.last_checked_at).toLocaleString()}`
                            : "Not yet tested"}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={testingConnId === conn.id}
                          onClick={() => void handleTestConnection(conn)}
                        >
                          {testingConnId === conn.id ? "Testing..." : "Test Connection"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card">
        <h3>AWS Lambda Notifier — Test Invocation</h3>
        <p className="muted" style={{ marginTop: 0, fontSize: "0.86rem" }}>
          Function:{" "}
          <code className="mono">
            {providers?.aws.lambda_function_name ?? "cda-deployment-notifier"}
          </code>{" "}
          (writes one record to DynamoDB and records the invocation in SQLite).
        </p>

        {!awsConfigured && (
          <div className="banner banner-warn">
            <strong>AWS: not configured.</strong> Set <code className="mono">AWS_PROFILE</code>{" "}
            (or ephemeral shell AWS credentials) before starting the backend to
            enable live Lambda invocations. See <code className="mono">docs/setup-aws.md</code>.
          </div>
        )}

        <form onSubmit={(e) => void handleInvokeLambda(e)}>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="lambda-dep">Deployment (optional)</label>
              <select
                id="lambda-dep"
                value={lambdaDepId}
                onChange={(e) => setLambdaDepId(e.target.value)}
              >
                <option value="">manual-test (unlinked)</option>
                {deployments.map((dep) => (
                  <option key={dep.id} value={dep.id}>
                    {dep.app_name} ({dep.target})
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="lambda-status">Status</label>
              <select
                id="lambda-status"
                value={lambdaStatus}
                onChange={(e) => setLambdaStatus(e.target.value)}
              >
                <option value="test">test</option>
                <option value="succeeded">succeeded</option>
                <option value="failed">failed</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="lambda-message">Message</label>
              <input
                id="lambda-message"
                type="text"
                value={lambdaMessage}
                onChange={(e) => setLambdaMessage(e.target.value)}
                maxLength={500}
                required
              />
            </div>
          </div>

          <div className="actions-row">
            <button
              type="submit"
              className="btn btn-primary"
              disabled={!awsConfigured || invoking}
              title={
                awsConfigured
                  ? "Invoke AWS Lambda notifier"
                  : "AWS is not configured on the backend"
              }
            >
              {invoking ? "Invoking..." : "Invoke Lambda (Test)"}
            </button>
          </div>
        </form>

        {invokeError && (
          <div className="banner banner-err" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
            {invokeError}
          </div>
        )}

        {invokeResult && (
          <div
            className={
              invokeResult.status === "succeeded"
                ? "banner banner-info"
                : "banner banner-err"
            }
            style={{ marginTop: "0.75rem", marginBottom: 0 }}
          >
            <strong>Invocation {invokeResult.status}:</strong>{" "}
            <span className="mono">{invokeResult.function_name}</span>
            {invokeResult.error_message && ` — ${invokeResult.error_message}`}
            {invokeResult.response_payload && (
              <pre className="code-box">
                {JSON.stringify(invokeResult.response_payload, null, 2)}
              </pre>
            )}
          </div>
        )}

        <h4 style={{ margin: "1rem 0 0.5rem 0", fontSize: "0.9rem" }}>
          Recent Invocations ({invocations.length})
        </h4>
        {invocations.length === 0 ? (
          <p className="muted" style={{ marginBottom: 0 }}>
            No Lambda invocations recorded yet.
          </p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Function</th>
                  <th>Deployment</th>
                  <th>Status</th>
                  <th>Message</th>
                  <th>Invoked</th>
                </tr>
              </thead>
              <tbody>
                {invocations.slice(0, 5).map((inv) => (
                  <tr key={inv.id}>
                    <td className="mono">{inv.function_name}</td>
                    <td className="mono">
                      {inv.deployment_id ? (
                        <Link to={`/deployments/${inv.deployment_id}`}>
                          {inv.deployment_id.slice(0, 8)}
                        </Link>
                      ) : (
                        "manual-test"
                      )}
                    </td>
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

      <div className="card">
        <h3>Recent Activity</h3>
        {loading && <p className="muted">Loading activity...</p>}
        {!loading && recent.length === 0 && (
          <p className="muted">
            No deployments yet.{" "}
            <Link to="/deployments/new">Create your first deployment record</Link>.
          </p>
        )}
        {!loading && recent.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>App</th>
                  <th>Target</th>
                  <th>Ref</th>
                  <th>Status</th>
                  <th>Live URL</th>
                  <th>Updated</th>
                </tr>
              </thead>
              <tbody>
                {recent.map((dep) => (
                  <tr key={dep.id}>
                    <td>
                      <Link to={`/deployments/${dep.id}`}>{dep.app_name}</Link>
                    </td>
                    <td>
                      <span className="badge badge-info">{dep.target}</span>
                    </td>
                    <td className="mono">{dep.repo_ref}</td>
                    <td>
                      <span className={statusBadgeClass(dep.status)}>
                        {dep.status}
                      </span>
                    </td>
                    <td className="muted mono" style={{ fontSize: "0.8rem" }}>
                      {dep.resource_endpoint ? (
                        <a
                          href={dep.resource_endpoint}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {dep.resource_endpoint}
                        </a>
                      ) : dep.jenkins_build_number !== null ? (
                        `#${dep.jenkins_build_number}`
                      ) : (
                        "Not triggered"
                      )}
                    </td>
                    <td className="muted">
                      {new Date(dep.updated_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}
