import { describe, expect, it, vi, beforeEach } from "vitest";
import {
  bootstrapRefresh,
  buildAuthHeaders,
  clearMemorySession,
  getMemorySession,
  logout,
} from "./session";

describe("session bootstrap", () => {
  beforeEach(() => {
    clearMemorySession();
    vi.restoreAllMocks();
  });

  it("stores access token on successful refresh", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ access_token: "jwt-token" }),
      }),
    );
    const session = await bootstrapRefresh();
    expect(session?.accessToken).toBe("jwt-token");
    expect(getMemorySession().accessToken).toBe("jwt-token");
  });

  it("clears memory state only on auth failure", async () => {
    getMemorySession().accessToken = "old";
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: false, status: 401, json: async () => ({}) }),
    );
    const session = await bootstrapRefresh();
    expect(session).toBeNull();
    expect(getMemorySession().accessToken).toBeNull();
  });

  it("retries once on 409 without clearing memory prematurely", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 409, json: async () => ({}) })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({ access_token: "after-409" }),
      });
    vi.stubGlobal("fetch", fetchMock);
    const session = await bootstrapRefresh();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(session?.accessToken).toBe("after-409");
  });

  it("logout clears memory session", async () => {
    getMemorySession().accessToken = "token";
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 204 }));
    await logout();
    expect(getMemorySession().accessToken).toBeNull();
  });
});

describe("csrf headers", () => {
  it("buildAuthHeaders includes CSRF for refresh/logout", () => {
    const headers = buildAuthHeaders({ accessToken: "a", csrfToken: "csrf-plain" });
    expect(headers["X-CSRF-Token"]).toBe("csrf-plain");
    expect(headers.Authorization).toBe("Bearer a");
  });
});
