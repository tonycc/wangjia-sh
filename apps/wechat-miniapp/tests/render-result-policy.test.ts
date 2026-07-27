import { describe, expect, it } from "vitest";

import type {
  RenderAsset,
  RenderJob,
  RenderJobStatus,
  RenderScene,
} from "../miniprogram/models/render";
import {
  getRenderFailureCopy,
  getResultImageUrls,
  getResultStatusCopy,
  getSelectedRenderAssets,
  getSelectedSceneAsset,
} from "../miniprogram/models/render";

function buildAsset(id: string, status: string): RenderAsset {
  return {
    height: 768,
    id,
    image_url: `https://assets.example.com/${id}.png`,
    scene_id: "scene-1",
    status,
    variant: status === "selected" ? "ai_primary" : "ai_repaired",
    width: 1024,
  };
}

function buildScene(
  overrides: Partial<RenderScene> = {},
  assets: RenderAsset[] = [],
): RenderScene {
  return {
    assets,
    id: "scene-1",
    job_id: "job-1",
    room_type: "living_room",
    status: "FAILED",
    ...overrides,
  };
}

function buildJob(
  status: RenderJobStatus,
  scenes: RenderScene[],
  overrides: Partial<RenderJob> = {},
): RenderJob {
  return {
    completed_scene_count: 0,
    failed_scene_count: status === "FAILED" || status === "EXPIRED" ? 1 : 0,
    id: "job-1",
    scenes,
    status,
    user_id: "user-1",
    ...overrides,
  };
}

describe("render result asset policy", () => {
  it("returns only the selected asset and never falls back to candidates", () => {
    const candidate = buildAsset("candidate", "candidate");
    const rejected = buildAsset("rejected", "rejected");
    const selected = buildAsset("selected", "selected");
    const scene = buildScene({ status: "SUCCEEDED" }, [candidate, rejected, selected]);
    const job = buildJob("SUCCEEDED", [scene], { completed_scene_count: 1 });

    expect(getSelectedSceneAsset(scene)).toEqual(selected);
    expect(getSelectedRenderAssets(job)).toEqual([selected]);
    expect(getResultImageUrls(job)).toEqual([selected.image_url]);
  });

  it("treats a succeeded job without selected assets as having no deliverable", () => {
    const scene = buildScene(
      { status: "SUCCEEDED" },
      [buildAsset("candidate", "candidate")],
    );
    const copy = getResultStatusCopy(
      buildJob("SUCCEEDED", [scene], { completed_scene_count: 1 }),
    );

    expect(copy.title).toBe("暂无可交付结果");
    expect(copy.note).toContain("没有通过质量检查");
  });
});

describe("render failure copy policy", () => {
  it.each([
    ["input_camera_invalid", "system", "input", "渲染信息需要调整"],
    ["capability_multi_image_unsupported", "system", "capability", "当前渲染方式暂不支持"],
    ["provider_timeout", "provider", "provider", "生成服务暂时不可用"],
    ["quality_structure_severe_drift", "system", "quality", "结果未通过质量检查"],
    ["asset_missing", "storage", "storage", "效果图保存失败"],
    ["storage_write_failed", "storage", "storage", "效果图保存失败"],
    ["database_commit_failed", "database", "database", "任务状态保存失败"],
    ["deadline_exceeded", "system", "deadline", "生成超时"],
    [
      "system_recovery_deadline_exceeded",
      "system",
      "deadline",
      "生成超时",
    ],
    [
      "system_automatic_recovery_exhausted",
      "system",
      "no_deliverable",
      "暂无可交付结果",
    ],
  ])(
    "maps %s to stable %s copy",
    (failureCode, failureOrigin, category, title) => {
      const scene = buildScene({
        failure_code: failureCode,
        failure_origin: failureOrigin,
        failure_reason: "provider internal detail must not reach users",
      });
      const job = buildJob("FAILED", [scene], {
        failure_summary: "raw backend summary must not reach users",
      });
      const copy = getRenderFailureCopy(job);

      expect(copy.category).toBe(category);
      expect(copy.title).toBe(title);
      expect(copy.note).not.toContain("provider internal");
      expect(copy.note).not.toContain("raw backend");
    },
  );

  it("maps expired jobs to the deadline copy even without a scene error code", () => {
    const copy = getRenderFailureCopy(
      buildJob("EXPIRED", [buildScene({ failure_code: null })]),
    );

    expect(copy.category).toBe("deadline");
    expect(copy.title).toBe("生成超时");
  });
});
