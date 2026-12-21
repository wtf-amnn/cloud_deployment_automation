import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  api,
  type Deployment,
  type DeploymentEvent,
  type DeploymentLogsResponse,
  type DeploymentStatus,
  type FirewallRule,
  type LambdaInvocation,
  type ProvidersStatusResponse,
} from "../api/client";

function statusBadgeClass(status: DeploymentStatus | string): string {
  if (status === "succeeded" || status === "verified") return "badge badge-ok";
  if (status === "failed" || status === "applied_mismatch") return "badge badge-err";
  if (status === "pending") return "badge badge-neutral";
  return "badge badge-warn";
}

export function DeploymentDetailPage() {
  const { id } = useParams();
  const [deployment, setDeployment] = useState<Deployment | null>(null);
  const [events, setEvents] = useState<DeploymentEvent[]>([]);
  const [logs, setLogs] = useState<DeploymentLogsResponse | null>(null);
  const [rules, setRules] = useState<FirewallRule[]>([]);
  const [invocations, setInvocations] = useState<LambdaInvocation[]>([]);
  const [providers, setProviders] = useState<ProvidersStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [triggering, setTriggering] = useState(false);
  const [showDestroyConfirm, setShowDestroyConfirm] = useState(false);
  const [destroyChecked, setDestroyChecked] = useState(false);
  const [destroying, setDestroying] = useState(false);

  const loadDetail = useCallback(async () => {
    if (!id) return;
    setLoading(true);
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
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void loadDetail();
  }, [loadDetail]);

  async function handleTrigger() {
    if (!deployment) return;
    setTriggering(true);
    setActionError(null);
    setActionMessage(null);
    try {
      const res = await api.triggerDeployment(deployment.id);
      setActionMessage(
        `Triggered Jenkins build${res.queue_url ? ` (queue: ${res.queue_url})` : ""}.`
      );
      await loadDetail();
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to trigger Jenkins build."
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
      setActionMessage(
        `Triggered Jenkins DESTROY build (approval gate required in Jenkins)${
          res.queue_url ? ` — queue: ${res.queue_url}` : ""
        }.`
      );
      setShowDestroyConfirm(false);
      setDestroyChecked(false);
      await loadDetail();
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

  const targetConfigured =
    deployment.target === "aws"
      ? Boolean(providers?.aws.configured)
      : Boolean(providers?.private.configured);
  const jenkinsConfigured = Boolean(providers?.jenkins.configured);
  const canTrigger = targetConfigured && jenkinsConfigured;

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
                ? "Trigger parameterized Jenkins pipeline"
                : "Requires both Jenkins and target provider to be configured"
            }
          >
            {triggering ? "Triggering..." : "Trigger Jenkins Build"}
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
            disabled={!canTrigger}
            onClick={() => {
              setShowDestroyConfirm((prev) => !prev);
              setDestroyChecked(false);
            }}
            title={
              canTrigger
                ? "Open destroy confirmation panel"
                : "Requires Jenkins and target provider to be configured"
            }
          >
            Destroy
          </button>
        </div>
      </header>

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
        <h3>Pipeline Logs</h3>
        <p className="muted">{logs?.message ?? "No logs available."}</p>
        {logs?.logs && <pre className="code-box">{logs.logs}</pre>}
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
