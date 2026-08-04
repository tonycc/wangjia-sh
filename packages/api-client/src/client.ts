import type { paths } from "./generated/schema";
import { apiRequest } from "./request";

type StyleTemplatesResponse =
  paths["/api/v1/style-templates"]["get"]["responses"][200]["content"]["application/json"];

type CreateRenderJobRequest =
  paths["/api/v1/render-jobs"]["post"]["requestBody"]["content"]["application/json"];

type RenderJobResponse =
  paths["/api/v1/render-jobs/{job_id}"]["get"]["responses"][200]["content"]["application/json"];

interface CreateRenderJobOptions {
  idempotencyKey?: string;
}

type CreateConsultLeadRequest =
  paths["/api/v1/leads"]["post"]["requestBody"]["content"]["application/json"];

type ConsultLeadResponse =
  paths["/api/v1/leads"]["post"]["responses"][201]["content"]["application/json"];

type WallEditCapabilitiesResponse =
  paths["/api/v1/structure-snapshots/{snapshot_id}/wall-edit-capabilities"]["get"]["responses"][200]["content"]["application/json"];

type ApplyWallEditsRequest =
  paths["/api/v1/structure-snapshots/{snapshot_id}/wall-edits"]["post"]["requestBody"]["content"]["application/json"];

type ApplyWallEditsResponse =
  paths["/api/v1/structure-snapshots/{snapshot_id}/wall-edits"]["post"]["responses"][200]["content"]["application/json"];

export const apiClient = {
  listStyleTemplates(): Promise<StyleTemplatesResponse> {
    return apiRequest<StyleTemplatesResponse>({
      method: "GET",
      path: "/api/v1/style-templates",
    });
  },

  createRenderJob(
    body: CreateRenderJobRequest,
    options?: CreateRenderJobOptions,
  ): Promise<RenderJobResponse> {
    return apiRequest<RenderJobResponse>({
      method: "POST",
      path: "/api/v1/render-jobs",
      body,
      headers: options?.idempotencyKey
        ? { "Idempotency-Key": options.idempotencyKey }
        : undefined,
    });
  },

  getRenderJob(jobId: string): Promise<RenderJobResponse> {
    return apiRequest<RenderJobResponse>({
      method: "GET",
      path: `/api/v1/render-jobs/${jobId}`,
    });
  },

  getWallEditCapabilities(snapshotId: string): Promise<WallEditCapabilitiesResponse> {
    return apiRequest<WallEditCapabilitiesResponse>({
      method: "GET",
      path: `/api/v1/structure-snapshots/${snapshotId}/wall-edit-capabilities`,
    });
  },

  applyWallEdits(
    snapshotId: string,
    body: ApplyWallEditsRequest,
    idempotencyKey: string,
  ): Promise<ApplyWallEditsResponse> {
    return apiRequest<ApplyWallEditsResponse>({
      method: "POST",
      path: `/api/v1/structure-snapshots/${snapshotId}/wall-edits`,
      body,
      headers: { "Idempotency-Key": idempotencyKey },
    });
  },

  submitConsultLead(body: CreateConsultLeadRequest): Promise<ConsultLeadResponse> {
    return apiRequest<ConsultLeadResponse>({
      method: "POST",
      path: "/api/v1/leads",
      body,
    });
  },
};
