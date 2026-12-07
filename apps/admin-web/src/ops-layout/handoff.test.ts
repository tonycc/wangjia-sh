import { afterEach, describe, expect, it, vi } from "vitest";
import { openPlanWindow, resolvePlanWindowUrl } from "./handoff";

describe("ops-layout handoff URL resolution", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("prepends production /admin/ base path when opening confirm and edit pages", () => {
    const query = "?plan=%7B%22plan_id%22%3A%223FO49I9ME0QE%22%7D";
    expect(
      resolvePlanWindowUrl(
        `/supply/admin/plan-layouts/confirm${query}`,
        "/admin/",
        "https://gzzyai.com",
      ),
    ).toBe(`https://gzzyai.com/admin/supply/admin/plan-layouts/confirm${query}`);

    expect(
      resolvePlanWindowUrl(
        `/supply/admin/plan-layouts/edit${query}`,
        "/admin",
        "https://gzzyai.com",
      ),
    ).toBe(`https://gzzyai.com/admin/supply/admin/plan-layouts/edit${query}`);
  });

  it("keeps root path in local development and avoids duplicating base prefix", () => {
    expect(
      resolvePlanWindowUrl(
        "/supply/admin/plan-layouts/confirm?plan=abc",
        "/",
        "http://localhost:5173",
      ),
    ).toBe("http://localhost:5173/supply/admin/plan-layouts/confirm?plan=abc");

    expect(
      resolvePlanWindowUrl(
        "/admin/supply/admin/plan-layouts/confirm?plan=abc",
        "/admin/",
        "https://gzzyai.com",
      ),
    ).toBe("https://gzzyai.com/admin/supply/admin/plan-layouts/confirm?plan=abc");
  });

  it("returns absolute http(s) URLs unchanged", () => {
    const absolute = "https://gzzyai.com/admin/supply/admin/plan-layouts/confirm?plan=1";
    expect(resolvePlanWindowUrl(absolute, "/admin/", "https://other.example")).toBe(absolute);
  });

  it("opens resolved URL in a new tab with noopener and noreferrer", () => {
    const openSpy = vi.spyOn(window, "open").mockReturnValue(null);
    openPlanWindow("/supply/admin/plan-layouts/confirm?plan=1");
    expect(openSpy).toHaveBeenCalledWith(
      `${window.location.origin}/supply/admin/plan-layouts/confirm?plan=1`,
      "_blank",
      "noopener,noreferrer",
    );
  });
});
