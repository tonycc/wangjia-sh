# 运营户型布局（ops plan layout）实施计划

日期：2026-10-20  
范围：`wangjia-sh`（API、admin-web、契约）+ `wangjia-sh-app`（小程序首次布局）  
依据：how 合成 + arena 候选 A 为底（交叉评判 28 vs 17），嫁接 B 的身份户型门面与 `StructureHash`。

## 目标

1. 运营搜索户型，查看与小程序同坐标系的自动家具布局，调整后保存。
2. 小程序首次写入本地方案时，优先采用运营种子，再对空房间跑 `defaultLayout`。
3. 已有本机 `LocalPlan` 不强制失效。

## 数据形状

- 表 `ops_plan_layouts`：唯一键 `(kujiale_plan_id, structure_content_hash)`。
- `structure_content_hash` = `layout_structure_hash(structure_snapshot_source(row))`，仅服务端构造。
- 载荷 `PlanLayoutSeed`：`schemaVersion: 1`、`catalogVersion`、`generatorVersion`、`furniture: dict[id, PlanFurniture]`（世界毫米，post-normalize）。
- 空 `furniture` PUT = 删除行。无行与空载荷对外同为「无运营偏好」。
- 房间匹配：不存 `room-N`；放置与跳过共用 `contains(polygon, furniturePoint)` / `fixed.length`。

## 合成决策

| 项 | 选择 |
| --- | --- |
| 基线 | A：PlanDocument 世界毫米种子 |
| 不采用 | B：mesh SVG、相对 AABB、IoU、Node worker、save≠publish |
| 嫁接 | 完整 identity 户型门面；`StructureHash` newtype；`openLayout` 可见加载态 |
| 权限 | `ops:plan_layout:write` + `render` 模块；Supply `/supply/admin/plan-layouts` |
| origin | 不扩展；种子件保持 `auto`/`user` |

## 吞吐检查点

1. **Blocking.** API：migration + model + `read_for_snapshot`/`write_for_snapshot` + consumer GET + ops GET/PUT + identity 户型 search/areas/communities/snapshots + 权限 seed + pytest。
2. **Independent.** API 绿后：小程序 `openPlan`/`regenerateLayout`/`resetRoom` 与 `packages/plan-editor` 抽出可并行准备，但 admin 画布依赖包根入口，须包可用后再接页面。
3. **Shared mutable.** 仅 `ops_plan_layouts` 一行写者 `write_for_snapshot`；浏览器草稿不入库。
4. **Smallest safe.** 单 owner 先交 API 单元；不开双 PR 写同一张表。

## 管理端手工路径

权限 `ops:plan_layout:write` 且模块 `render`。入口是供应链运营壳「户型布局」，路径 `/supply/admin/plan-layouts`。

1. 填写城市或关键词，搜索户型。
2. 点「打开」。表格下方的编辑区显示「正在读取户型结构…」，此时请求是 `POST /api/v1/ops/floorplans/{plan_id}/snapshots`，回来后再 `GET /api/v1/ops/plan-layouts/{structure_snapshot_id}`。画布坐标与小程序 `importStructure` 之后的世界毫米一致，空房间已是 `defaultLayout`。
3. 拖动、旋转 90° 或删除家具。第一次改某间房间时，该间当前全部家具进入种子。删掉这间最后一件后，自动布局会把这间补回来。
4. 「保存布局」提交当前种子和 CAS `expected_version`。
5. 若另一位运营已保存，接口返回 409。页面提示「这份布局刚被别人保存，已重新打开服务器上的版本。」并重新走第 2 步，不合并两份家具。

## 验证单元顺序

1. API + pytest（哈希键、CAS、空删、consumer 404）。
2. OpenAPI 导出 + api-client 生成 + admin typecheck 契约。
3. 小程序：读种子 + `compose` 进 `openPlan`（可用包内函数或暂留本地 `placeSeed`）。
4. `packages/plan-editor` 抽出 + 现有布局夹具回归。
5. admin-web 页：搜索 / openLayout 加载态 / 编辑 / save。
6. 端到端：PUT 种子 → 清本机缓存 → 小程序首次打开见运营件。

## 不做

- 不写 `structure_snapshots` 私有列，不复活 `furniture_layout_overrides` / 云端 `plan_documents`。
- 不在服务端求解家具。
- 首发不刷用户已有 `LocalPlan`。
