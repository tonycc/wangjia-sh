# Projects

项目列表 lets a user browse projects, search by code/name/address, and open the `新建项目` dialog.

## Sub-features

- `projects-list` loads `/supply/projects`.
- `projects-search` uses placeholder `搜索项目编号、项目名称或项目地址`.
- `projects-create-open` opens dialog title `新建项目`.
- `projects-detail` opens a project detail when a row exists.

## How to get to it (user POV)

- Sidebar: `项目列表`.
- Direct URL: `http://127.0.0.1:5173/supply/projects`.

## Driving it with cursor-ide-browser

Preconditions:

- Logged in as seed admin with `project:read` (write needed for create).
- Doctor green.

- **Open list.** Go to `/supply/projects`. Confirm button `新建项目` and the search field.
- **Search.** Enter a known project code/name fragment if the table has rows; otherwise assert empty/table state without error banners.
- **Open create.** Click `新建项目`. Dialog shows fields with placeholders `请输入项目编号`, `请输入项目名称`, etc.
- **Cancel.** Dismiss without save unless running a full create/delete fixture cycle with unique `VERIFY-<RUN_ID>` code.
- **Proof.** Artifacts under `artifacts/<RUN_ID>/projects/` showing list chrome and, if opened, the create dialog.

## Gotchas

- Project codes may be auto-suggested via API; do not invent collisions with existing codes when creating fixtures.
- Phone fields require 11-digit test numbers—use clearly fake numbers (e.g. `13800138000` only if allowed by local policy); never real customer phones in artifacts.
- Empty list (`暂无` / empty table) is acceptable proof for list-load when the tenant has no projects.
