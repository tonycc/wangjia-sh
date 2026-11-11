# admin-web verification map

This directory is the maintained source for verifying user-facing behavior of the Vue admin SPA. Read this index before driving, then use the matching feature file as the recipe.

## Baseline preconditions

- Launch via `.cursor/skills/verify-admin-web/scripts/launch.sh` and keep its `RUN_ID`.
- Run `.cursor/skills/verify-admin-web/scripts/doctor.sh` and require all checks OK.
- Admin at `http://127.0.0.1:5173`, API at `http://127.0.0.1:8001` with `/readyz` ready.
- Seed account `admin@wangjia.ai` / `admin123` (local identity seed).
- Drive with **cursor-ide-browser** MCP tools. Clear site storage before login proofs.
- Never drive an instance without a doctor pass. Refuse concurrent locks on the shared stack.

## Driving conventions

- Start every recipe from logged-out `/login` unless the feature says otherwise.
- Prefer visible labels, placeholders, and nav text over CSS selectors or coordinates.
- Treat account strings and routes as literal.
- Restore any created fixture rows (products/projects) after mutation proofs; keep artifacts.

## Proof and skip reporting

- Capture before/after ARIA snapshots and an after screenshot under `artifacts/<RUN_ID>/<feature-id>/`.
- Mutation proof includes a second read of the list or detail, not only a toast.
- Record the feature ID and entry URL in `NOTES.md`.
- An unreachable entry point is a failure with the unmet precondition—do not claim another path verified it.

## Feature entry contract

Each feature file: H1 + one paragraph, then exactly four H2s — `Sub-features`, `How to get to it (user POV)`, `Driving it with cursor-ide-browser`, `Gotchas`.

## Features

- [Login](./login.md) — role selection, then supply-web sign-in, redirect, bad credentials.
- [Ops dashboard](./ops-dashboard.md) — 概览 metrics and recent lists.
- [Material products](./material-products.md) — 产品管理 list, search, create dialog.
- [Projects](./projects.md) — 项目列表 search and create dialog.
- [Quantities](./quantities.md) — 算量单列表 load and empty/populated states.
