import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiRequest } = vi.hoisted(() => ({ apiRequest: vi.fn() }));

vi.mock("./client", () => ({ apiRequest }));

import { getQuantitySyncRecord, listQuantitySyncRecords } from "./quantity";

describe("quantity sync record API", () => {
  beforeEach(() => {
    apiRequest.mockReset();
  });

  it("lists sync records through the backend endpoint", async () => {
    apiRequest.mockResolvedValue({ total: 0, items: [] });

    await listQuantitySyncRecords({ keyword: "XM-001", status: "failed" });

    expect(apiRequest).toHaveBeenCalledWith({
      method: "GET",
      path: "/api/v1/supply/quantities/sync-records",
      query: { keyword: "XM-001", status: "failed" },
    });
  });

  it("encodes the sync record id in the detail endpoint", async () => {
    apiRequest.mockResolvedValue({});

    await getQuantitySyncRecord("model/001");

    expect(apiRequest).toHaveBeenCalledWith({
      method: "GET",
      path: "/api/v1/supply/quantities/sync-records/model%2F001",
    });
  });
});
