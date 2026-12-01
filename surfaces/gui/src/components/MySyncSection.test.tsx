// Settings ▸ Sync renders the login form when signed out and the actions when signed in.
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";

vi.mock("../api", () => ({
  getMySyncStatus: vi.fn(async () => ({
    configured: false,
    server: "http://127.0.0.1:8787",
    username: "",
    last_sync: 0,
  })),
  mySyncLogin: vi.fn(async () => ({
    ok: true,
    configured: true,
    server: "http://127.0.0.1:8787",
    username: "demo",
    last_sync: 0,
  })),
  mySyncLogout: vi.fn(async () => ({ configured: false, server: "", username: "", last_sync: 0 })),
  mySyncNow: vi.fn(async () => ({
    ok: true,
    pushed_sessions: 1,
    pushed_settings: 3,
    pulled_sessions: 0,
    pulled_settings: 0,
    last_sync: 1,
  })),
}));

import { MySyncSection } from "./MySyncSection";

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("MySyncSection", () => {
  it("shows the login form when not configured", async () => {
    render(<MySyncSection />);
    await waitFor(() => expect(screen.getByText("Register and sign in")).toBeTruthy());
    expect(screen.getByText("Server URL")).toBeTruthy();
  });

  it("shows the sync actions once signed in", async () => {
    const api = await import("../api");
    (api.getMySyncStatus as any).mockResolvedValue({
      configured: true,
      server: "http://127.0.0.1:8787",
      username: "demo",
      last_sync: 5,
    });
    render(<MySyncSection />);
    await waitFor(() => expect(screen.getByText("Sync now")).toBeTruthy());
    expect(screen.getByText("Sign out of sync")).toBeTruthy();
  });
});