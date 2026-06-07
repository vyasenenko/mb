import { describe, expect, it } from "vitest";
import { buildAuthHeaders } from "./session";

describe("csrf contract", () => {
  it("refresh/logout headers include CSRF when token present", () => {
    const headers = buildAuthHeaders({ accessToken: null, csrfToken: "csrf-plain-token" });
    expect(headers["X-CSRF-Token"]).toBe("csrf-plain-token");
    expect(headers["X-Client-Platform"]).toBe("web");
  });
});
