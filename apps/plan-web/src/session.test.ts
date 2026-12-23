import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const load = async (signedInBefore: boolean) => {
  vi.resetModules();
  localStorage.clear();
  if (signedInBefore) localStorage.setItem("plan-web:signed-in", "1");
  const [session, client] = await Promise.all([import("./session"), import("./api/client")]);
  return { session, client };
};
beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("session", () => {
  it("does not send a returning user to the home page when the network fails", async () => {
    const { session, client } = await load(true);
    expect(session.status.value).toBe("checking");
    vi.spyOn(client.api, "me").mockRejectedValueOnce(new client.ApiError(0, "NETWORK", "网络连接失败"));
    await session.checkSession();
    expect([session.status.value, session.startupError.value]).toEqual(["checking", "网络连接失败"]);
    vi.spyOn(client.api, "me").mockRejectedValueOnce(new client.ApiError(401, "SESSION_EXPIRED", ""));
    await session.checkSession();
    expect([session.status.value, session.startupError.value]).toEqual(["out", ""]);
  });

  it("asks once for several expired requests, then retries each", async () => {
    const { session, client } = await load(true);
    const again = () => {
      let calls = 0;
      return vi.fn(async () => {
        if (calls++ === 0) throw new client.ApiError(401, "SESSION_EXPIRED", "");
        return "ok";
      });
    };
    const [a, b] = [again(), again()];
    const both = Promise.all([session.withSession(a), session.withSession(b)]);
    await vi.waitFor(() => expect(session.relogin.value).not.toBeNull());
    session.relogin.value!.done(true);
    await expect(both).resolves.toEqual(["ok", "ok"]);
    expect([a, b].map((run) => run.mock.calls.length)).toEqual([2, 2]);
    expect(session.relogin.value).toBeNull();
  });

  it("returns null when the user closes the login box, and passes other errors on", async () => {
    const { session, client } = await load(true);
    const pending = session.withSession(async () => { throw new client.ApiError(401, "SESSION_EXPIRED", ""); });
    await vi.waitFor(() => expect(session.relogin.value).not.toBeNull());
    session.relogin.value!.done(false);
    await expect(pending).resolves.toBeNull();
    await expect(session.withSession(async () => { throw new client.ApiError(500, "X", "坏了"); })).rejects.toMatchObject({ message: "坏了" });
  });
});
