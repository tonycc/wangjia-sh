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
  paths["/api/v1/render-jobs/{job_id}/leads"]["post"]["requestBody"]["content"]["application/json"];

type ConsultLeadResponse =
  paths["/api/v1/render-jobs/{job_id}/leads"]["post"]["responses"][201]["content"]["application/json"];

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

  submitConsultLead(jobId: string, body: CreateConsultLeadRequest): Promise<ConsultLeadResponse> {
    return apiRequest<ConsultLeadResponse>({
      method: "POST",
      path: `/api/v1/render-jobs/${jobId}/leads`,
      body,
    });
  },
};
