export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export type TargetType = "private" | "aws";

export type DeploymentStatus =
  | "pending"
  | "planning"
  | "awaiting_approval"
  | "provisioning"
  | "configuring"
  | "health_checking"
  | "succeeded"
  | "failed";

export type FirewallDirection = "inbound" | "outbound";
export type FirewallProtocol = "tcp" | "udp" | "icmp";
export type FirewallAction = "allow" | "deny";

export interface HealthResponse {
  status: string;
  timestamp: string;
  version: string;
}

export interface Connection {
  id: string;
  name: string;
  target: TargetType;
  description: string | null;
  config: Record<string, unknown>;
  status: "unconfigured" | "unknown" | "connected" | "error";
  last_checked_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface Deployment {
  id: string;
  app_name: string;
  repo_url: string;
  repo_ref: string;
  target: TargetType;
  connection_id: string | null;
  config: Record<string, unknown>;
  status: DeploymentStatus;
  jenkins_build_number: number | null;
  jenkins_build_url: string | null;
  resource_id: string | null;
  resource_endpoint: string | null;
  created_at: string;
  updated_at: string;
}

export interface DeploymentCreateInput {
  app_name: string;
  repo_url: string;
  repo_ref: string;
  target: TargetType;
  connection_id?: string | null;
  config: Record<string, unknown>;
}

export interface DeploymentPlanResponse {
  implemented: boolean;
  message: string;
  validated_request: DeploymentCreateInput;
  estimated_steps: string[];
}

export interface DeploymentLogsResponse {
  deployment_id: string;
  jenkins_build_number: number | null;
  logs: string;
  message: string;
}

export interface DeploymentEvent {
  id: string;
  deployment_id: string;
  event_type: string;
  from_status: string | null;
  to_status: string | null;
  message: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface FirewallRule {
  id: string;
  deployment_id: string;
  direction: FirewallDirection;
  protocol: FirewallProtocol;
  port_start: number | null;
  port_end: number | null;
  source_cidr: string;
  action: FirewallAction;
  description: string | null;
  applied_state: string;
  created_at: string;
  updated_at: string;
}

export interface FirewallRuleInput {
  direction: FirewallDirection;
  protocol: FirewallProtocol;
  port_start?: number | null;
  port_end?: number | null;
  source_cidr: string;
  action: FirewallAction;
  description?: string | null;
}

export interface FirewallPlanResponse {
  operation: string;
  summary: string;
  requires_extra_confirmation: boolean;
  warnings: string[];
  provider_configured: boolean;
  provider_kind?: string | null;
  note: string;
}

export interface ObservedFirewallRule {
  rule_id: string | null;
  direction: FirewallDirection;
  protocol: FirewallProtocol;
  port_start: number | null;
  port_end: number | null;
  source_cidr: string;
  action: FirewallAction;
  description: string | null;
}

export interface FirewallApplyResponse {
  applied: boolean;
  verified: boolean;
  message: string;
  requires_extra_confirmation: boolean;
  warnings: string[];
  provider_kind?: string | null;
  observed_rules: ObservedFirewallRule[];
}

export interface FirewallVerifyResponse {
  verified: boolean;
  message: string;
  provider_kind?: string | null;
  observed_rules: ObservedFirewallRule[];
}

export interface LambdaInvocation {
  id: string;
  deployment_id: string | null;
  function_name: string;
  payload: Record<string, unknown>;
  response_payload: Record<string, unknown> | null;
  status: string;
  error_message: string | null;
  invoked_at: string;
}

export interface ConnectionTestResponse {
  id: string;
  status: string;
  implemented: boolean;
  message: string;
}

export interface DeploymentHealthCheckResponse {
  deployment_id: string;
  endpoint: string | null;
  reachable: boolean;
  status_code: number | null;
  body: Record<string, unknown> | string | null;
  checked_at: string;
  message: string;
}

export interface TriggerResponse {
  triggered: boolean;
  mode?: string;
  approval_required?: boolean;
  message?: string;
  status_code?: number;
  queue_url?: string | null;
  trigger_url?: string;
  destroy_mode?: boolean;
  destroyed?: boolean;
  freed_port?: number | null;
  app_id?: string;
}

export interface ProviderEntryStatus {
  configured: boolean;
  auth_configured?: boolean;
  multi_app?: boolean;
  kind?: string | null;
  region?: string;
  lambda_function_name?: string;
  label: string;
  reason?: string;
  url?: string | null;
  job_name?: string;
}

export interface ProvidersStatusResponse {
  github_token_configured?: boolean;
  private: ProviderEntryStatus;
  aws: ProviderEntryStatus;
  jenkins: ProviderEntryStatus;
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function extractErrorMessage(body: unknown, fallback: string): string {
  if (!body || typeof body !== "object") return fallback;
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === "object") {
          const loc = Array.isArray((item as { loc?: unknown }).loc)
            ? (item as { loc: unknown[] }).loc.slice(1).join(".")
            : "";
          const msg = String((item as { msg?: unknown }).msg ?? "Invalid value");
          return loc ? `${loc}: ${msg}` : msg;
        }
        return String(item);
      })
      .join("; ");
  }
  return fallback;
}

async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });

  if (response.status === 204) {
    return undefined as T;
  }

  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }

  if (!response.ok) {
    throw new ApiError(
      response.status,
      extractErrorMessage(body, `HTTP ${response.status} error from backend`)
    );
  }

  return body as T;
}

export const api = {
  getHealth: () => apiRequest<HealthResponse>("/api/v1/health"),

  getProvidersStatus: () =>
    apiRequest<ProvidersStatusResponse>("/api/v1/providers/status"),

  listConnections: () => apiRequest<Connection[]>("/api/v1/connections"),

  createConnection: (input: {
    name: string;
    target: TargetType;
    description?: string | null;
    config?: Record<string, unknown>;
  }) =>
    apiRequest<Connection>("/api/v1/connections", {
      method: "POST",
      body: JSON.stringify(input),
    }),

  testConnection: (id: string) =>
    apiRequest<ConnectionTestResponse>(
      `/api/v1/connections/${encodeURIComponent(id)}/test`,
      { method: "POST" }
    ),

  listDeployments: (params?: { status?: string; target?: string }) => {
    const query = new URLSearchParams();
    if (params?.status) query.set("status", params.status);
    if (params?.target) query.set("target", params.target);
    const qs = query.toString();
    return apiRequest<Deployment[]>(`/api/v1/deployments${qs ? `?${qs}` : ""}`);
  },

  getDeployment: (id: string) =>
    apiRequest<Deployment>(`/api/v1/deployments/${encodeURIComponent(id)}`),

  createDeployment: (input: DeploymentCreateInput) =>
    apiRequest<Deployment>("/api/v1/deployments", {
      method: "POST",
      body: JSON.stringify(input),
    }),

  planDeployment: (input: DeploymentCreateInput) =>
    apiRequest<DeploymentPlanResponse>("/api/v1/deployments/plan", {
      method: "POST",
      body: JSON.stringify(input),
    }),

  getDeploymentLogs: (id: string) =>
    apiRequest<DeploymentLogsResponse>(
      `/api/v1/deployments/${encodeURIComponent(id)}/logs`
    ),

  getDeploymentEvents: (id: string) =>
    apiRequest<DeploymentEvent[]>(
      `/api/v1/deployments/${encodeURIComponent(id)}/events`
    ),

  checkDeploymentHealth: (id: string) =>
    apiRequest<DeploymentHealthCheckResponse>(
      `/api/v1/deployments/${encodeURIComponent(id)}/health-check`,
      { method: "POST" }
    ),

  listFirewallRules: (deploymentId: string) =>
    apiRequest<FirewallRule[]>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/firewall-rules`
    ),

  createFirewallRule: (deploymentId: string, input: FirewallRuleInput) =>
    apiRequest<FirewallRule>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/firewall-rules`,
      { method: "POST", body: JSON.stringify(input) }
    ),

  updateFirewallRule: (
    deploymentId: string,
    ruleId: string,
    input: Partial<FirewallRuleInput>
  ) =>
    apiRequest<FirewallRule>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/firewall-rules/${encodeURIComponent(ruleId)}`,
      { method: "PATCH", body: JSON.stringify(input) }
    ),

  deleteFirewallRule: (deploymentId: string, ruleId: string) =>
    apiRequest<void>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/firewall-rules/${encodeURIComponent(ruleId)}`,
      { method: "DELETE" }
    ),

  planFirewallRule: (
    deploymentId: string,
    input: FirewallRuleInput & { operation: "add" | "update" | "delete"; rule_id?: string | null }
  ) =>
    apiRequest<FirewallPlanResponse>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/firewall-rules/plan`,
      { method: "POST", body: JSON.stringify(input) }
    ),

  listLiveFirewallRules: (deploymentId: string) =>
    apiRequest<ObservedFirewallRule[]>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/firewall-rules/live`
    ),

  applyFirewallRule: (
    deploymentId: string,
    input: FirewallRuleInput & {
      operation: "add" | "update" | "delete";
      rule_id?: string | null;
      extra_confirmed?: boolean;
    }
  ) =>
    apiRequest<FirewallApplyResponse>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/firewall-rules/apply`,
      { method: "POST", body: JSON.stringify(input) }
    ),

  verifyFirewallRules: (deploymentId: string) =>
    apiRequest<FirewallVerifyResponse>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/firewall-rules/verify`,
      { method: "POST" }
    ),

  triggerDeployment: (
    deploymentId: string,
    options?: { github_token?: string; approval_required?: boolean }
  ) =>
    apiRequest<TriggerResponse>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/trigger`,
      {
        method: "POST",
        body: options ? JSON.stringify(options) : undefined,
      }
    ),

  destroyDeployment: (deploymentId: string, confirmed: boolean) =>
    apiRequest<TriggerResponse>(
      `/api/v1/deployments/${encodeURIComponent(deploymentId)}/destroy`,
      { method: "POST", body: JSON.stringify({ confirmed }) }
    ),

  invokeLambda: (input: {
    deployment_id?: string | null;
    function_name?: string;
    payload: Record<string, unknown>;
  }) =>
    apiRequest<LambdaInvocation>("/api/v1/lambda/invoke", {
      method: "POST",
      body: JSON.stringify(input),
    }),

  listLambdaInvocations: (deploymentId?: string) => {
    const qs = deploymentId
      ? `?deployment_id=${encodeURIComponent(deploymentId)}`
      : "";
    return apiRequest<LambdaInvocation[]>(`/api/v1/lambda/invocations${qs}`);
  },
};
