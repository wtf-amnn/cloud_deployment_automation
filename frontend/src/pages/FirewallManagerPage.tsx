import { type FormEvent, useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  api,
  type Deployment,
  type FirewallAction,
  type FirewallApplyResponse,
  type FirewallDirection,
  type FirewallPlanResponse,
  type FirewallProtocol,
  type FirewallRule,
  type FirewallVerifyResponse,
  type ObservedFirewallRule,
  type ProvidersStatusResponse,
} from "../api/client";

function ruleStateBadgeClass(state: string): string {
  if (state === "verified") return "badge badge-ok";
  if (state === "failed" || state === "applied_mismatch") return "badge badge-err";
  return "badge badge-warn";
}

function formatPorts(start: number | null, end: number | null): string {
  if (start === null) return "all";
  if (end === null || start === end) return String(start);
  return `${start}-${end}`;
}

export function FirewallManagerPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialDepId = searchParams.get("deployment") ?? "";

  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [providers, setProviders] = useState<ProvidersStatusResponse | null>(null);
  const [selectedId, setSelectedId] = useState(initialDepId);
  const [rules, setRules] = useState<FirewallRule[]>([]);
  const [liveRules, setLiveRules] = useState<ObservedFirewallRule[]>([]);
  const [loadingDeps, setLoadingDeps] = useState(true);
  const [loadingRules, setLoadingRules] = useState(false);
  const [loadingLive, setLoadingLive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  // Form state (shared for create, edit, plan, apply)
  const [editingRuleId, setEditingRuleId] = useState<string | null>(null);
  const [direction, setDirection] = useState<FirewallDirection>("inbound");
  const [protocol, setProtocol] = useState<FirewallProtocol>("tcp");
  const [portStart, setPortStart] = useState("8080");
  const [portEnd, setPortEnd] = useState("8080");
  const [sourceCidr, setSourceCidr] = useState("10.0.0.0/24");
  const [action, setAction] = useState<FirewallAction>("allow");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [planning, setPlanning] = useState(false);
  const [applying, setApplying] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [extraConfirmed, setExtraConfirmed] = useState(false);
  const [planResult, setPlanResult] = useState<FirewallPlanResponse | null>(null);
  const [applyResult, setApplyResult] = useState<FirewallApplyResponse | null>(null);
  const [verifyResult, setVerifyResult] = useState<FirewallVerifyResponse | null>(null);

  const selectedDeployment =
    deployments.find((d) => d.id === selectedId) ?? null;

  const isAwsTarget = selectedDeployment?.target === "aws";
  const providerConfigured = selectedDeployment
    ? isAwsTarget
      ? Boolean(providers?.aws.configured)
      : Boolean(providers?.private.configured)
    : false;

  const loadDeployments = useCallback(async () => {
    setLoadingDeps(true);
    setError(null);
    try {
      const [list, prov] = await Promise.all([
        api.listDeployments(),
        api.getProvidersStatus().catch(() => null),
      ]);
      setDeployments(list);
      setProviders(prov);
      setSelectedId((prev) => {
        if (prev && list.some((d) => d.id === prev)) return prev;
        return list[0]?.id ?? "";
      });
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load deployments."
      );
    } finally {
      setLoadingDeps(false);
    }
  }, []);

  const loadRules = useCallback(async (deploymentId: string) => {
    if (!deploymentId) {
      setRules([]);
      return;
    }
    setLoadingRules(true);
    setError(null);
    try {
      const list = await api.listFirewallRules(deploymentId);
      setRules(list);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load firewall rules."
      );
    } finally {
      setLoadingRules(false);
    }
  }, []);

  const loadLiveRules = useCallback(async (deploymentId: string) => {
    if (!deploymentId) {
      setLiveRules([]);
      return;
    }
    setLoadingLive(true);
    setError(null);
    try {
      const observed = await api.listLiveFirewallRules(deploymentId);
      setLiveRules(observed);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to query live firewall rules."
      );
    } finally {
      setLoadingLive(false);
    }
  }, []);

  useEffect(() => {
    void loadDeployments();
  }, [loadDeployments]);

  useEffect(() => {
    if (selectedId) {
      void loadRules(selectedId);
      if (searchParams.get("deployment") !== selectedId) {
        setSearchParams({ deployment: selectedId }, { replace: true });
      }
    }
  }, [selectedId, loadRules, searchParams, setSearchParams]);

  useEffect(() => {
    if (isAwsTarget && action === "deny") {
      setAction("allow");
    }
  }, [isAwsTarget, action]);

  function buildFormInput() {
    return {
      direction,
      protocol,
      port_start:
        protocol === "icmp"
          ? null
          : portStart.trim()
            ? Number(portStart)
            : null,
      port_end:
        protocol === "icmp"
          ? null
          : portEnd.trim()
            ? Number(portEnd)
            : null,
      source_cidr: sourceCidr.trim(),
      action,
      description: description.trim() || null,
    };
  }

  function resetForm() {
    setEditingRuleId(null);
    setDirection("inbound");
    setProtocol("tcp");
    setPortStart("8080");
    setPortEnd("8080");
    setSourceCidr("10.0.0.0/24");
    setAction("allow");
    setDescription("");
    setFormError(null);
    setPlanResult(null);
    setExtraConfirmed(false);
  }

  async function handlePlanPreview() {
    if (!selectedId) return;
    setFormError(null);
    setPlanResult(null);
    setApplyResult(null);
    setExtraConfirmed(false);
    setPlanning(true);
    try {
      const result = await api.planFirewallRule(selectedId, {
        operation: editingRuleId ? "update" : "add",
        rule_id: editingRuleId,
        ...buildFormInput(),
      });
      setPlanResult(result);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "Failed to generate firewall plan."
      );
    } finally {
      setPlanning(false);
    }
  }

  async function handleApplyFromForm() {
    if (!selectedId) return;
    setFormError(null);
    setApplyResult(null);
    setApplying(true);
    try {
      const result = await api.applyFirewallRule(selectedId, {
        operation: editingRuleId ? "update" : "add",
        rule_id: editingRuleId,
        ...buildFormInput(),
        extra_confirmed: extraConfirmed,
      });
      setApplyResult(result);
      setLiveRules(result.observed_rules);
      await loadRules(selectedId);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "Failed to apply firewall rule."
      );
    } finally {
      setApplying(false);
    }
  }

  async function handleApplySavedRule(
    rule: FirewallRule,
    operation: "add" | "delete"
  ) {
    if (!selectedId) return;
    setError(null);
    setApplyResult(null);
    setApplying(true);
    try {
      const result = await api.applyFirewallRule(selectedId, {
        operation,
        rule_id: rule.id,
        direction: rule.direction,
        protocol: rule.protocol,
        port_start: rule.port_start,
        port_end: rule.port_end,
        source_cidr: rule.source_cidr,
        action: rule.action,
        description: rule.description,
        extra_confirmed: false,
      });
      setApplyResult(result);
      setLiveRules(result.observed_rules);
      await loadRules(selectedId);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to apply rule to provider."
      );
    } finally {
      setApplying(false);
    }
  }

  async function handleVerify() {
    if (!selectedId) return;
    setError(null);
    setVerifyResult(null);
    setVerifying(true);
    try {
      const result = await api.verifyFirewallRules(selectedId);
      setVerifyResult(result);
      setLiveRules(result.observed_rules);
      await loadRules(selectedId);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to verify firewall rules."
      );
    } finally {
      setVerifying(false);
    }
  }

  function startEdit(rule: FirewallRule) {
    setEditingRuleId(rule.id);
    setDirection(rule.direction);
    setProtocol(rule.protocol);
    setPortStart(rule.port_start !== null ? String(rule.port_start) : "");
    setPortEnd(rule.port_end !== null ? String(rule.port_end) : "");
    setSourceCidr(rule.source_cidr);
    setAction(rule.action);
    setDescription(rule.description ?? "");
    setFormError(null);
    setPlanResult(null);
    setExtraConfirmed(false);
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!selectedId) return;
    setFormError(null);
    setSaving(true);

    const payload = buildFormInput();

    try {
      if (editingRuleId) {
        await api.updateFirewallRule(selectedId, editingRuleId, payload);
      } else {
        await api.createFirewallRule(selectedId, payload);
      }
      resetForm();
      await loadRules(selectedId);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "Failed to save firewall rule."
      );
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(ruleId: string) {
    if (!selectedId) return;
    setError(null);
    try {
      await api.deleteFirewallRule(selectedId, ruleId);
      if (editingRuleId === ruleId) resetForm();
      await loadRules(selectedId);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to delete firewall rule."
      );
    }
  }

  const applyBlockedByConfirm = Boolean(
    planResult?.requires_extra_confirmation && !extraConfirmed
  );

  return (
    <section>
      <header className="page-header">
        <div>
          <h2>Firewall Manager</h2>
          <p>
            Plan, apply, and verify UFW host firewall rules (private target) or
            allow-only AWS Security Group rules.
          </p>
        </div>
      </header>

      {!providerConfigured ? (
        <div className="banner banner-warn">
          <strong>Not yet applied to any provider:</strong>{" "}
          {selectedDeployment
            ? isAwsTarget
              ? "AWS is not configured (no IAM credentials or AWS_PROFILE set). See docs/setup-aws.md."
              : "No private hypervisor host is configured. See docs/setup-private-hypervisor.md."
            : "No deployment provider is configured yet."}{" "}
          Rules saved here persist in SQLite as{" "}
          <code className="mono">pending_apply</code>. Use{" "}
          <strong>Preview Plan</strong> to inspect dry-run warnings before saving.
        </div>
      ) : (
        <div className="banner banner-info">
          <strong>Live provider enabled:</strong>{" "}
          {isAwsTarget
            ? `AWS Security Group management (${providers?.aws.region ?? "aws"}) — stateful, allow-only.`
            : `${providers?.private.label ?? "Private host firewall"} — UFW plan → apply → verify.`}
        </div>
      )}

      {error && <div className="banner banner-err">{error}</div>}

      {loadingDeps && <p className="muted">Loading deployments...</p>}

      {!loadingDeps && deployments.length === 0 && (
        <div className="card">
          <p className="muted">
            Create a deployment first before defining firewall rules.{" "}
            <Link to="/deployments/new">Go to New Deployment</Link>.
          </p>
        </div>
      )}

      {!loadingDeps && deployments.length > 0 && (
        <>
          <div className="card">
            <div className="actions-row" style={{ justifyContent: "space-between" }}>
              <div className="field" style={{ maxWidth: 420, width: "100%", marginBottom: 0 }}>
                <label htmlFor="fw-deployment">Deployment</label>
                <select
                  id="fw-deployment"
                  value={selectedId}
                  onChange={(e) => {
                    setSelectedId(e.target.value);
                    setLiveRules([]);
                    setApplyResult(null);
                    setVerifyResult(null);
                    resetForm();
                  }}
                >
                  {deployments.map((dep) => (
                    <option key={dep.id} value={dep.id}>
                      {dep.app_name} ({dep.target}) — {dep.status}
                    </option>
                  ))}
                </select>
              </div>
              <div className="actions-row">
                <button
                  type="button"
                  className="btn"
                  onClick={() => void loadLiveRules(selectedId)}
                  disabled={!providerConfigured || loadingLive}
                >
                  {loadingLive ? "Loading Live..." : "Refresh Live Rules"}
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => void handleVerify()}
                  disabled={!providerConfigured || verifying}
                >
                  {verifying ? "Verifying..." : "Verify Against Provider"}
                </button>
              </div>
            </div>
            {isAwsTarget && (
              <p className="muted" style={{ marginTop: "0.6rem", fontSize: "0.84rem", marginBottom: 0 }}>
                AWS Security Groups are allow-only (stateful, no explicit deny
                rules). Explicit deny rules require a Network ACL and are
                rejected by the backend for AWS targets.
              </p>
            )}
          </div>

          <form className="card" onSubmit={(e) => void handleSubmit(e)}>
            <h3>{editingRuleId ? "Edit Firewall Rule" : "Add Firewall Rule"}</h3>
            {formError && <div className="banner banner-err">{formError}</div>}

            <div className="form-grid">
              <div className="field">
                <label htmlFor="fw-direction">Direction</label>
                <select
                  id="fw-direction"
                  value={direction}
                  onChange={(e) =>
                    setDirection(e.target.value as FirewallDirection)
                  }
                >
                  <option value="inbound">inbound</option>
                  <option value="outbound">outbound</option>
                </select>
              </div>

              <div className="field">
                <label htmlFor="fw-action">Action</label>
                <select
                  id="fw-action"
                  value={action}
                  onChange={(e) => setAction(e.target.value as FirewallAction)}
                >
                  <option value="allow">allow</option>
                  <option value="deny" disabled={isAwsTarget}>
                    {isAwsTarget ? "deny (unsupported on AWS SG)" : "deny"}
                  </option>
                </select>
              </div>

              <div className="field">
                <label htmlFor="fw-protocol">Protocol</label>
                <select
                  id="fw-protocol"
                  value={protocol}
                  onChange={(e) =>
                    setProtocol(e.target.value as FirewallProtocol)
                  }
                >
                  <option value="tcp">tcp</option>
                  <option value="udp">udp</option>
                  <option value="icmp">icmp</option>
                </select>
              </div>

              <div className="field">
                <label htmlFor="fw-cidr">Source / Destination CIDR</label>
                <input
                  id="fw-cidr"
                  type="text"
                  value={sourceCidr}
                  onChange={(e) => setSourceCidr(e.target.value)}
                  placeholder="203.0.113.10/32"
                  required
                />
              </div>

              {protocol !== "icmp" && (
                <>
                  <div className="field">
                    <label htmlFor="fw-port-start">Port Start</label>
                    <input
                      id="fw-port-start"
                      type="number"
                      min={1}
                      max={65535}
                      value={portStart}
                      onChange={(e) => setPortStart(e.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="fw-port-end">Port End</label>
                    <input
                      id="fw-port-end"
                      type="number"
                      min={1}
                      max={65535}
                      value={portEnd}
                      onChange={(e) => setPortEnd(e.target.value)}
                    />
                  </div>
                </>
              )}

              <div className="field">
                <label htmlFor="fw-desc">Description (optional)</label>
                <input
                  id="fw-desc"
                  type="text"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Allow sample app HTTP"
                />
              </div>
            </div>

            <div className="actions-row" style={{ marginTop: "0.5rem" }}>
              <button
                type="button"
                className="btn"
                onClick={() => void handlePlanPreview()}
                disabled={planning || saving || applying}
              >
                {planning ? "Planning..." : "Preview Plan"}
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={saving || planning || applying}
              >
                {saving
                  ? "Saving..."
                  : editingRuleId
                    ? "Save Changes"
                    : "Save Rule to DB"}
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => void handleApplyFromForm()}
                disabled={
                  !providerConfigured ||
                  applying ||
                  planning ||
                  saving ||
                  applyBlockedByConfirm
                }
                title={
                  !providerConfigured
                    ? "Provider is not configured"
                    : applyBlockedByConfirm
                      ? "Check the extra confirmation checkbox below first"
                      : "Apply rule to real provider and verify"
                }
              >
                {applying ? "Applying..." : "Apply to Provider"}
              </button>
              {editingRuleId && (
                <button
                  type="button"
                  className="btn"
                  onClick={resetForm}
                  disabled={saving || applying}
                >
                  Cancel Edit
                </button>
              )}
            </div>

            {planResult && (
              <div
                className={
                  planResult.requires_extra_confirmation
                    ? "banner banner-err"
                    : "banner banner-info"
                }
                style={{ marginTop: "0.9rem", marginBottom: 0 }}
              >
                <div>
                  <strong>Dry-run plan:</strong> {planResult.summary}
                </div>
                {planResult.warnings.length > 0 && (
                  <ul style={{ margin: "0.4rem 0 0 1.2rem", padding: 0 }}>
                    {planResult.warnings.map((w) => (
                      <li key={w}>{w}</li>
                    ))}
                  </ul>
                )}
                {planResult.requires_extra_confirmation && (
                  <label
                    style={{
                      display: "flex",
                      gap: "0.5rem",
                      alignItems: "center",
                      marginTop: "0.6rem",
                      cursor: "pointer",
                      fontWeight: 600,
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={extraConfirmed}
                      onChange={(e) => setExtraConfirmed(e.target.checked)}
                    />
                    I explicitly confirm applying this sensitive/broad rule change.
                  </label>
                )}
                <div style={{ marginTop: "0.35rem", fontSize: "0.82rem" }}>
                  {planResult.note}
                </div>
              </div>
            )}

            {applyResult && (
              <div
                className={
                  applyResult.applied && applyResult.verified
                    ? "banner banner-info"
                    : "banner banner-err"
                }
                style={{ marginTop: "0.9rem", marginBottom: 0 }}
              >
                <strong>
                  {applyResult.applied
                    ? applyResult.verified
                      ? "Applied & Verified:"
                      : "Applied (Verification Mismatch):"
                    : "Apply Failed:"}
                </strong>{" "}
                {applyResult.message}
              </div>
            )}
          </form>

          {verifyResult && (
            <div
              className={
                verifyResult.verified ? "banner banner-info" : "banner banner-warn"
              }
            >
              <strong>
                {verifyResult.verified ? "Verified:" : "Verification Mismatch:"}
              </strong>{" "}
              {verifyResult.message}
            </div>
          )}

          <div className="card">
            <h3>Desired Rules in Database ({rules.length})</h3>
            {loadingRules && <p className="muted">Loading rules...</p>}
            {!loadingRules && rules.length === 0 && (
              <p className="muted">
                No rules configured for this deployment yet.
              </p>
            )}
            {!loadingRules && rules.length > 0 && (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Direction</th>
                      <th>Action</th>
                      <th>Protocol</th>
                      <th>Ports</th>
                      <th>CIDR</th>
                      <th>Description</th>
                      <th>State</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rules.map((rule) => (
                      <tr key={rule.id}>
                        <td>{rule.direction}</td>
                        <td>{rule.action}</td>
                        <td className="mono">{rule.protocol}</td>
                        <td className="mono">
                          {formatPorts(rule.port_start, rule.port_end)}
                        </td>
                        <td className="mono">{rule.source_cidr}</td>
                        <td className="muted">{rule.description ?? "—"}</td>
                        <td>
                          <span className={ruleStateBadgeClass(rule.applied_state)}>
                            {rule.applied_state}
                          </span>
                        </td>
                        <td>
                          <div className="actions-row">
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => startEdit(rule)}
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={!providerConfigured || applying}
                              onClick={() => void handleApplySavedRule(rule, "add")}
                              title={
                                providerConfigured
                                  ? "Apply this rule to provider and verify"
                                  : "Provider not configured"
                              }
                            >
                              Apply
                            </button>
                            <button
                              type="button"
                              className="btn btn-sm btn-danger"
                              onClick={() => void handleDelete(rule.id)}
                            >
                              Delete
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card">
            <h3>Live Provider Rules ({liveRules.length})</h3>
            {!providerConfigured ? (
              <p className="muted" style={{ marginBottom: 0 }}>
                Configure {isAwsTarget ? "AWS credentials/profile" : "a private hypervisor target"} to
                query live rules directly from the provider.
              </p>
            ) : liveRules.length === 0 ? (
              <p className="muted" style={{ marginBottom: 0 }}>
                Click <strong>Refresh Live Rules</strong> or{" "}
                <strong>Verify Against Provider</strong> to inspect active rules.
              </p>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Rule ID</th>
                      <th>Direction</th>
                      <th>Action</th>
                      <th>Protocol</th>
                      <th>Ports</th>
                      <th>CIDR</th>
                      <th>Description</th>
                    </tr>
                  </thead>
                  <tbody>
                    {liveRules.map((lr, idx) => (
                      <tr key={lr.rule_id ?? `${lr.direction}-${lr.protocol}-${lr.port_start}-${lr.source_cidr}-${idx}`}>
                        <td className="mono">{lr.rule_id ?? "—"}</td>
                        <td>{lr.direction}</td>
                        <td>{lr.action}</td>
                        <td className="mono">{lr.protocol}</td>
                        <td className="mono">
                          {formatPorts(lr.port_start, lr.port_end)}
                        </td>
                        <td className="mono">{lr.source_cidr}</td>
                        <td className="muted">{lr.description ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
