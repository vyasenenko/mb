import { describe, expect, it } from "vitest";
import { NextRequest } from "next/server";
import { middleware } from "./middleware";

describe("middleware", () => {
  it("redirects to login when pickup_session is absent", () => {
    const request = new NextRequest("http://localhost/dashboard");
    const response = middleware(request);
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toContain("/login");
  });

  it("allows protected route when pickup_session present", () => {
    const request = new NextRequest("http://localhost/dashboard", {
      headers: { cookie: "pickup_session=1" },
    });
    const response = middleware(request);
    expect(response.status).toBe(200);
  });
});
