import { useCallback, useEffect, useState } from "react";
import { API_BASE_URL, type HealthResponse } from "../api/client";

type HealthState =
  | { kind: "loading" }
  | { kind: "healthy"; data: HealthResponse }
  | { kind: "unreachable"; error: string };

export function HealthWidget() {
  const [state, setState] = useState<HealthState>({ kind: "loading" });

  const checkHealth = useCallback(async () => {
    setState({ kind: "loading" });
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/health`, {
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        setState({
          kind: "unreachable",
          error: `HTTP ${response.status} from backend`,
        });
        return;
      }
      const data = (await response.json()) as HealthResponse;
      if (data.status === "healthy") {
        setState({ kind: "healthy", data });
      } else {
        setState({
          kind: "unreachable",
          error: `Unexpected status: ${String(data.status)}`,
        });
      }
    } catch {
      setState({
        kind: "unreachable",
        error: `Cannot reach backend at ${API_BASE_URL}`,
      });
    }
  }, []);

  useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  return (
    <div className="health-widget" data-testid="health-widget">
      <div className="health-row">
        <strong>Backend API</strong>
        {state.kind === "loading" && (
          <span className="badge badge-warn">checking</span>
        )}
        {state.kind === "healthy" && (
          <span className="badge badge-ok">healthy</span>
        )}
        {state.kind === "unreachable" && (
          <span className="badge badge-err">unreachable</span>
        )}
      </div>

      {state.kind === "healthy" && (
        <div className="health-meta">
          <div>v{state.data.version}</div>
          <div>{state.data.timestamp}</div>
        </div>
      )}

      {state.kind === "unreachable" && (
        <div className="health-meta">{state.error}</div>
      )}

      <div>
        <button
          type="button"
          className="btn"
          onClick={() => void checkHealth()}
          disabled={state.kind === "loading"}
        >
          Refresh
        </button>
      </div>
    </div>
  );
}
