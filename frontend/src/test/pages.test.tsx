import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DeploymentDetailPage } from "../pages/DeploymentDetailPage";
import { FirewallManagerPage } from "../pages/FirewallManagerPage";
import { HistoryPage } from "../pages/HistoryPage";
import { OverviewPage } from "../pages/OverviewPage";

describe("Dashboard page unit tests (mocked fetch)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders deployments returned by /api/v1/deployments in History (mocked fetch)", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => [
        {
          id: "dep-123",
          app_name: "sample-app",
          repo_url: "https://github.com/example/sample-app.git",
          repo_ref: "main",
          target: "private",
          connection_id: null,
          config: { app_port: 8080 },
          status: "pending",
          jenkins_build_number: null,
          jenkins_build_url: null,
          resource_id: null,
          resource_endpoint: null,
          created_at: "2026-12-21T10:00:00Z",
          updated_at: "2026-12-21T10:00:00Z",
        },
      ],
    } as Response);

    render(
      <MemoryRouter>
        <HistoryPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText("sample-app")).toBeInTheDocument();
    });
    expect(screen.getByText("Not yet triggered")).toBeInTheDocument();
  });

  it("labels Firewall Manager clearly as not yet applied when unconfigured (mocked fetch)", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/providers/status")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            private: { configured: false, label: "Private: not configured" },
            aws: { configured: false, label: "AWS: not configured" },
            jenkins: { configured: false, label: "Jenkins: not configured" },
          }),
        } as Response;
      }
      return {
        ok: true,
        status: 200,
        json: async () => [],
      } as Response;
    });

    render(
      <MemoryRouter>
        <FirewallManagerPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(
        screen.getByText(/Not yet applied to any provider/i)
      ).toBeInTheDocument();
    });
  });

  it("invokes AWS Lambda test control on Overview and renders invocation history (mocked fetch)", async () => {
    let invocations = [
      {
        id: "inv-1",
        deployment_id: null,
        function_name: "cda-deployment-notifier",
        payload: { status: "test", message: "Initial record" },
        response_payload: { ok: true, notification_id: "n-1" },
        status: "succeeded",
        error_message: null,
        invoked_at: "2026-12-21T12:00:00Z",
      },
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/deployments")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/connections")) {
        return { ok: true, status: 200, json: async () => [] } as Response;
      }
      if (url.includes("/providers/status")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            private: { configured: false, label: "Private: not configured" },
            aws: {
              configured: true,
              region: "us-east-1",
              lambda_function_name: "cda-deployment-notifier",
              label: "AWS: configured (us-east-1)",
            },
            jenkins: { configured: true, label: "Jenkins: configured" },
          }),
        } as Response;
      }
      if (url.includes("/lambda/invoke") && init?.method === "POST") {
        const created = {
          id: "inv-2",
          deployment_id: null,
          function_name: "cda-deployment-notifier",
          payload: { status: "test", message: "Manual test invocation from dashboard." },
          response_payload: { ok: true, notification_id: "mock-n2" },
          status: "succeeded",
          error_message: null,
          invoked_at: "2026-12-21T12:05:00Z",
        };
        invocations = [created, ...invocations];
        return { ok: true, status: 201, json: async () => created } as Response;
      }
      if (url.includes("/lambda/invocations")) {
        return { ok: true, status: 200, json: async () => invocations } as Response;
      }
      return { ok: true, status: 200, json: async () => [] } as Response;
    });

    render(
      <MemoryRouter>
        <OverviewPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText("Initial record")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Invoke Lambda/i }));

    await waitFor(() => {
      expect(screen.getByText(/Invocation succeeded:/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/mock-n2/i)).toBeInTheDocument();
  });

  it("blocks applying broad SSH on AWS Firewall Manager until extra confirmation is checked (mocked fetch)", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/providers/status")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            private: { configured: false, label: "Private: not configured" },
            aws: { configured: true, region: "us-east-1", label: "AWS: configured (us-east-1)" },
            jenkins: { configured: true, label: "Jenkins: configured" },
          }),
        } as Response;
      }
      if (url.endsWith("/deployments")) {
        return {
          ok: true,
          status: 200,
          json: async () => [
            {
              id: "dep-aws-1",
              app_name: "sample-app",
              repo_url: "https://github.com/example/sample-app.git",
              repo_ref: "main",
              target: "aws",
              connection_id: null,
              config: { app_port: 8080, exposure: "internal" },
              status: "succeeded",
              jenkins_build_number: 1,
              jenkins_build_url: "http://127.0.0.1:8081/job/cloud-deploy-pipeline/1/",
              resource_id: "sg-mock123",
              resource_endpoint: "http://198.51.100.10:8080",
              created_at: "2026-12-21T10:00:00Z",
              updated_at: "2026-12-21T10:00:00Z",
            },
          ],
        } as Response;
      }
      if (url.includes("/firewall-rules/plan") && init?.method === "POST") {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            operation: "add",
            summary: "ADD AWS Security Group allow rule on sg-mock123: inbound allow tcp port 22 from 0.0.0.0/0",
            requires_extra_confirmation: true,
            warnings: ["Broad inbound allow (0.0.0.0/0) exposes sensitive port(s) [22]."],
            provider_configured: true,
            provider_kind: "aws",
            note: "Plan ready.",
          }),
        } as Response;
      }
      return { ok: true, status: 200, json: async () => [] } as Response;
    });

    render(
      <MemoryRouter>
        <FirewallManagerPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText(/Live provider enabled:/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Preview Plan/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/explicitly confirm applying this sensitive\/broad rule change/i)
      ).toBeInTheDocument();
    });

    const applyBtn = screen.getByRole("button", { name: /Apply to Provider/i });
    expect(applyBtn).toBeDisabled();

    fireEvent.click(
      screen.getByRole("checkbox", {
        name: /explicitly confirm applying this sensitive\/broad rule change/i,
      })
    );
    expect(applyBtn).toBeEnabled();
  });

  it("requires explicit confirmation before triggering destroy on DeploymentDetailPage (mocked fetch)", async () => {
    const destroyCalls: unknown[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/destroy") && init?.method === "POST") {
        destroyCalls.push(JSON.parse(String(init.body)));
        return {
          ok: true,
          status: 202,
          json: async () => ({
            triggered: true,
            destroy_mode: true,
            queue_url: "http://127.0.0.1:8081/queue/item/42/",
          }),
        } as Response;
      }
      if (url.includes("/providers/status")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            private: { configured: false, label: "Private: not configured" },
            aws: { configured: true, region: "us-east-1", label: "AWS: configured (us-east-1)" },
            jenkins: { configured: true, label: "Jenkins: configured" },
          }),
        } as Response;
      }
      if (url.endsWith("/deployments/dep-aws-1")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: "dep-aws-1",
            app_name: "sample-app",
            repo_url: "https://github.com/example/sample-app.git",
            repo_ref: "main",
            target: "aws",
            connection_id: null,
            config: { app_port: 8080, exposure: "internal" },
            status: "succeeded",
            jenkins_build_number: 7,
            jenkins_build_url: "http://127.0.0.1:8081/job/cloud-deploy-pipeline/7/",
            resource_id: "sg-mock123",
            resource_endpoint: "http://198.51.100.10:8080",
            created_at: "2026-12-21T10:00:00Z",
            updated_at: "2026-12-21T10:00:00Z",
          }),
        } as Response;
      }
      if (url.includes("/logs")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            deployment_id: "dep-aws-1",
            jenkins_build_number: 7,
            logs: "OK",
            message: "Live Jenkins console log for build #7.",
          }),
        } as Response;
      }
      return { ok: true, status: 200, json: async () => [] } as Response;
    });

    render(
      <MemoryRouter initialEntries={["/deployments/dep-aws-1"]}>
        <Routes>
          <Route path="/deployments/:id" element={<DeploymentDetailPage />} />
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText("sample-app")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /^Destroy$/i }));
    const confirmBtn = screen.getByRole("button", { name: /Confirm Destroy/i });
    expect(confirmBtn).toBeDisabled();

    fireEvent.click(screen.getByRole("checkbox"));
    expect(confirmBtn).toBeEnabled();
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(screen.getByText(/Triggered Jenkins DESTROY build/i)).toBeInTheDocument();
    });
    expect(destroyCalls).toEqual([{ confirmed: true }]);
  });
});
