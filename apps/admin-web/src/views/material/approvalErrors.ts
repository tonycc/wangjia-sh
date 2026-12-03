import { ApiClientError, getErrorMessage } from "../../api/client";
import type { ProductItem } from "../../api/material";

/** 提审失败时把后端 `detail.products` 拼到提示里，便于定位具体产品 */
export function describeSubmitError(
  error: unknown,
  productById: Map<string, Pick<ProductItem, "name">> = new Map(),
): string {
  const message = getErrorMessage(error, "提交审核失败");
  if (!(error instanceof ApiClientError)) return message;
  if (error.code === "WORKFLOW_DEFINITION_MISSING") return "审批流未配置或不可用，请联系企业管理员检查审批流配置";
  const products = error.detail?.products;
  if (!Array.isArray(products) || products.length === 0) return message;
  const lines = products.slice(0, 5).map((entry) => {
    const row = (entry ?? {}) as { product_id?: unknown; name?: unknown; reason?: unknown };
    const id = typeof row.product_id === "string" ? row.product_id : "";
    const name = typeof row.name === "string" && row.name ? row.name : productById.get(id)?.name ?? id;
    const reason = typeof row.reason === "string" ? row.reason : "";
    return reason ? `${name}（${reason}）` : name;
  });
  const more = products.length > 5 ? ` 等 ${products.length} 款` : "";
  return `${message}：${lines.join("、")}${more}`;
}
