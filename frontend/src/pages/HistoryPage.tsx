import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  api,
  type Deployment,
  type DeploymentStatus,
} from "../api/client";

const STATUS_OPTIONS: DeploymentStatus[] = [
  "pending",
  "planning",
  "awaiting_approval",
  "provisioning",
  "configuring",
  "health_checking",
  "succeeded",
  "failed",
];

function statusBadgeClass(status: DeploymentStatus): string {
  if (status === "succeeded") return "badge badge-ok";
  if (status === "failed") return "badge badge-err";
  if (status === "pending") return "badge badge-neutral";
  return "badge badge-warn";
}

export function HistoryPage() {
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [targetFilter, setTargetFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadDeployments = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listDeployments({
        status: statusFilter || undefined,
        target: targetFilter || undefined,
      });
      setDeployments(list);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load deployment history."
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter, targetFilter]);

  useEffect(() => {
    void loadDeployments();
  }, [loadDeployments]);

  return (
    <section>
      <header className="page-header">
        <div>
          <h2>History</h2>
          <p>All deployment records stored in SQLite.</p>
        </div>
        <div className="actions-row">
          <button
            type="button"
            className="btn"
            onClick={() => void loadDeployments()}
            disabled={loading}
          >
            Refresh
          </button>
          <Link to="/deployments/new" className="btn btn-primary">
            New Deployment
          </Link>
        </div>
      </header>

      <div className="card">
        <div className="filters-row">
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="filter-status">Status</label>
            <select
              id="filter-status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="">All statuses</option>
              {STATUS_OPTIONS.map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          </div>

          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="filter-target">Target</label>
            <select
              id="filter-target"
              value={targetFilter}
              onChange={(e) => setTargetFilter(e.target.value)}
            >
              <option value="">All targets</option>
              <option value="private">private</option>
              <option value="aws">aws</option>
            </select>
          </div>
        </div>

        {error && <div className="banner banner-err">{error}</div>}
        {loading && <p className="muted">Loading history...</p>}
        {!loading && !error && deployments.length === 0 && (
          <p className="muted">No deployments match the current filters.</p>
        )}

        {!loading && deployments.length > 0 && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Application</th>
                  <th>Target</th>
                  <th>Repository</th>
                  <th>Status</th>
                  <th>Live URL</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {deployments.map((dep) => (
                  <tr key={dep.id}>
                    <td>
                      <Link to={`/deployments/${dep.id}`}>{dep.app_name}</Link>
                    </td>
                    <td>
                      <span className="badge badge-info">{dep.target}</span>
                    </td>
                    <td>
                      <div className="mono" style={{ fontSize: "0.8rem" }}>
                        {dep.repo_url}
                      </div>
                      <div className="muted mono" style={{ fontSize: "0.75rem" }}>
                        @{dep.repo_ref}
                      </div>
                    </td>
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
                        "Not yet triggered"
                      )}
                    </td>
                    <td className="muted">
                      {new Date(dep.created_at).toLocaleString()}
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
