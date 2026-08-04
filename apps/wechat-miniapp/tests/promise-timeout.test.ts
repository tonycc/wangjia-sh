import { describe, expect, it } from "vitest";

import { withTimeout } from "../miniprogram/lib/render-space";

describe("render-space promise timeout", () => {
  it("returns a settled value before the deadline", async () => {
    await expect(withTimeout(Promise.resolve("ok"), 50, "timeout")).resolves.toBe("ok");
  });

  it("rejects a hung operation so the render flow can degrade", async () => {
    await expect(
      withTimeout(new Promise<string>(() => undefined), 5, "snapshot timeout"),
    ).rejects.toThrow("snapshot timeout");
  });
});
