import { describe, expect, it } from "vitest";

import type {
  RenderAsset,
  RenderJob,
  RenderJobStatus,
  RenderScene,
} from "../miniprogram/models/render";
import {
  getResultSourceLabel,
  getRenderFailureCopy,
  getResultImageUrls,
  getResultStatusCopy,
  getSceneResultKind,
  getShadowQualityText,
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

  it("uses selected_asset_id as the authoritative selected pointer", () => {
    const statusSelected = buildAsset("status-selected", "selected");
    const pointerSelected = buildAsset("pointer-selected", "candidate");
    const scene = buildScene(
      { selected_asset_id: pointerSelected.id, status: "SUCCEEDED" },
      [statusSelected, pointerSelected],
    );

    expect(getSelectedSceneAsset(scene)).toEqual(pointerSelected);
    expect(getSceneResultKind(scene)).toBe("ai_result");
  });

  it("labels recent results and camera previews without treating them as current AI output", () => {
    const recent = buildAsset("recent", "selected");
    const waitingScene = buildScene({ result_state: "pending", status: "FAILED" });
    const previewScene = buildScene({
      camera_viewport: {
        camera_hash: "a".repeat(64),
        camera_preset_id: "preset-1",
        eye_x_mm: 100,
        eye_y_mm: 100,
        preview_asset_id: "client-preview:hash",
        preview_content_hash: "b".repeat(64),
        target_x_mm: 200,
        target_y_mm: 200,
        viewport_contract_version: "camera_viewport_v2",
      },
      result_state: "preview_only",
      status: "PENDING",
    });

    expect(getSceneResultKind(waitingScene, recent)).toBe("recent_result");
    expect(getResultSourceLabel("recent_result")).toBe("最近一次 AI 效果图");
    expect(getSceneResultKind(previewScene)).toBe("camera_preview");
    expect(getResultSourceLabel("camera_preview")).toBe("机位预览");
  });

  it("shows shadow quality progress without hiding the selected result", () => {
    const selected = buildAsset("selected", "selected");
    const scene = buildScene({
      assets: [selected],
      selected_asset_id: selected.id,
      shadow_quality: {
        decision: "FAIL",
        issue_codes: ["unexpected_opening"],
        manual_review_status: "not_configured",
        mode: "shadow",
        report_count: 2,
        report_types: ["deterministic", "semantic"],
        status: "completed",
      },
      status: "SUCCEEDED",
    });

    expect(getSelectedSceneAsset(scene)).toEqual(selected);
    expect(getShadowQualityText(scene)).toBe("质量观察：发现待复核问题");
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
