import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { HealthWidget } from "../components/HealthWidget";

describe("Phase 1 frontend smoke tests", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("runs the Vitest test harness cleanly", () => {
    expect(1 + 1).toBe(2);
  });

  it("shows healthy state when backend responds ok (mocked fetch)", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        status: "healthy",
        timestamp: "2026-12-21T10:30:00+00:00",
        version: "0.1.0",
      }),
    } as Response);

    render(<HealthWidget />);

    await waitFor(() => {
      expect(screen.getByText("healthy")).toBeInTheDocument();
    });
    expect(screen.getByText("v0.1.0")).toBeInTheDocument();
  });

  it("shows unreachable state when backend request fails (mocked fetch)", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(
      new TypeError("Failed to fetch")
    );

    render(<HealthWidget />);

    await waitFor(() => {
      expect(screen.getByText("unreachable")).toBeInTheDocument();
    });
    expect(screen.getByText(/Cannot reach backend/i)).toBeInTheDocument();
  });
});
