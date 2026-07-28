import { getAppConfig } from "./api";

// 双轨并存开关:运营端 feature_flags.render_space_plan_enabled 决定 C 端效果图页
// 使用 2D 平面选机位版本(render-space-plan)还是 3D 预览版本(render-space)。
// 读取失败/未拉取到时一律回退 3D 链路(与后端默认 False 一致)。
const STORAGE_KEY = "ai-interior-render-space-plan-enabled";

export function readCachedPlanEnabled(): boolean {
  try {
    return wx.getStorageSync(STORAGE_KEY) === true;
  } catch {
    return false;
  }
}

// 拉取运营端开关并写入缓存;失败保留旧缓存(首次无缓存=3D)。
// 在进入布局确认页时调用,当次跳转使用缓存值,下次进页生效新值。
export async function refreshRenderSpaceVariant(): Promise<boolean> {
  try {
    const config = await getAppConfig();
    const enabled = config.render_space_plan_enabled === true;
    try {
      wx.setStorageSync(STORAGE_KEY, enabled);
    } catch {
      // 缓存失败不影响当次结果
    }
    return enabled;
  } catch {
    return readCachedPlanEnabled();
  }
}

// 效果图页路由:按开关选择双轨路径
export function resolveRenderSpaceUrl(snapshotId: string): string {
  const page = readCachedPlanEnabled()
    ? "/pages/render-space-plan/index"
    : "/pages/render-space/index";
  return `${page}?snapshotId=${encodeURIComponent(snapshotId)}`;
}
