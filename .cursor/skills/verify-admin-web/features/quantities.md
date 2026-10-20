# Quantities

算量单列表 shows quantity sheets synced from SU / created in-app, with search by project name or code. Sheets are not created from this list alone—sync and project flows feed them.

## Sub-features

- `quantities-list` loads `/supply/quantities`.
- `quantities-search` uses placeholder `搜索项目名称或编号`.
- `quantities-empty` shows `暂无算量单` when the tenant has none.
- `quantities-detail` opens a sheet detail when a row exists.
- `quantities-sync-records` reaches `/supply/quantities/sync-records` via nav `同步记录`.

## How to get to it (user POV)

- Sidebar: `算量单列表`.
- Sidebar: `同步记录`.
- Direct URL: `http://127.0.0.1:5173/supply/quantities`.

## Driving it with cursor-ide-browser

Preconditions:

- Logged in as seed admin with `quantity:read`.
- Doctor green.

- **Open list.** Navigate to `/supply/quantities`. Confirm search placeholder `搜索项目名称或编号`.
- **Empty or populated.** If empty, table/empty-text `暂无算量单` is the success end state. If rows exist, click one and confirm detail URL `/supply/quantities/<id>`.
- **Search.** When rows exist, type a project name fragment and confirm filtering.
- **Sync records.** Click nav `同步记录`. URL is `/supply/quantities/sync-records` and the page loads without error.
- **Proof.** Artifacts under `artifacts/<RUN_ID>/quantities/` showing list (empty or with rows) and optionally sync-records.

## Gotchas

- Do not fail the feature solely because no SU sync data exists—`quantities-empty` is a mapped sub-feature.
- Creating a sheet requires upstream sync or project tooling; do not invent an incomplete create path to force a green check.
- Material-matching sub-routes are out of this seed file; add them when mapping deeper quantity ops.
