---
name: verify-admin-web
description: Drive the wangjia-sh Vue admin-web against a local FastAPI stack to prove user-facing supply/ops behavior. Use when verifying login, dashboard, materials, projects, or quantities in the real browser UI—not unit tests.
---

# Verify admin-web

This skill proves the **admin-web** SPA (`apps/admin-web`) as the primary user surface in this repo. Secondary surfaces (FastAPI at `:8001`, WeChat miniapp in `tonycc/wangjia-sh-app`) are out of scope except as dependencies of the admin UI.

Agents read this cold. Follow Launch → Doctor → Drive → Evidence → Cleanup in order. Prefer the helpers under `.cursor/skills/verify-admin-web/scripts/`; do not invent alternate ports or kill shared Docker services.

## Launch

Repo root is the working directory for every helper.

```sh
.cursor/skills/verify-admin-web/scripts/launch.sh
```

What launch does:

1. Acquires an exclusive lock at `.cursor/skills/verify-admin-web/.run/lock` (refuses if another verification run holds it).
2. Ensures Docker deps + migrations via `scripts/start-local.sh --no-model-derivation` only when API is not already healthy. Model-derivation worker is skipped for admin UI proofs.
3. Starts `npm run dev:admin` only when `http://127.0.0.1:5173/` is not already serving.
4. Writes ownership into `.cursor/skills/verify-admin-web/.run/state.env` (`API_PID`, `ADMIN_PID`, `STARTED_API`, `STARTED_ADMIN`, `RUN_ID`).
5. Waits until ready: `GET http://127.0.0.1:8001/readyz` returns JSON `status=ready`, and `GET http://127.0.0.1:5173/` returns HTTP 200.

Ready means usable for login—not merely that a process listens. Migrations run before API start when launch starts the stack itself.

Default URLs:

| Surface | URL |
| --- | --- |
| Admin SPA | http://127.0.0.1:5173/ |
| Role selection | http://127.0.0.1:5173/login |
| Tenant admin login | http://127.0.0.1:5173/login/tenant-admin |
| Platform login | http://127.0.0.1:5173/login/platform |
| API | http://127.0.0.1:8001 |
| API ready | http://127.0.0.1:8001/readyz |

Local credentials (seeded when `AI_INTERIOR_ENVIRONMENT=local`):

- Account: `admin@wangjia.ai`
- Password: `admin123`
- Entry: `/login` 选择「企业管理员」，再以 supply-web 登录（tenant subject → `/supply`）

Do not put real production passwords into artifacts. Prefer the seeded local account above; `${AI_INTERIOR_ADMIN_LOCAL_USERNAME}@internal` from `apps/api/.env` is only a fallback when the seeded account is absent.

### Isolation

Postgres (`15432`), Redis (`16379`), MinIO (`9000`), API (`8001`), and Vite (`5173`) are **shared host ports**. Two full stacks cannot run side by side without colliding on the database. Therefore:

- Refuse a second verification lock rather than driving the same SPA session twice.
- Never kill Docker Compose or processes you did not record in `state.env`.
- Before login proofs, clear the browser tab’s `localStorage` / `sessionStorage` for `http://127.0.0.1:5173` so you do not inherit the developer’s session.

## Doctor

```sh
.cursor/skills/verify-admin-web/scripts/doctor.sh
```

Read-only. Exit 0 only when all of the following hold:

- Lock/state file present for the current run (or `VERIFY_ALLOW_ADHOC=1` for a one-off health peek).
- `readyz` → `{"status":"ready",...}`.
- Admin root HTTP 200 and HTML contains a Vite/Vue shell marker (`id="app"` or `/src/main.ts`).
- Port listeners on `8001` and `5173` exist.
- Login probe with the local seed account against `POST /api/v1/auth/login` (`client_id=supply-web`) returns HTTP 200 and an `access_token`.

If doctor fails, fix launch (or report the exact check) before driving.

## Drive

Harness: **cursor-ide-browser** MCP (`browser_navigate`, `browser_lock`, `browser_snapshot`, `browser_click`, `browser_type` / `browser_fill`, `browser_take_screenshot`, unlock when done).

Conventions:

1. Run `doctor.sh` first whenever anything looks off.
2. Open a dedicated tab to `http://127.0.0.1:5173/login` (or the feature’s entry URL). Prefer background automation (omit `position`) unless the user asks to watch.
3. Prefer accessible names and visible labels from Element Plus: placeholders `邮箱或手机号` / `输入密码`, button `登录`, nav labels from `SupplyLayout` (`概览`, `产品管理`, `项目列表`, `算量单列表`).
4. Avoid coordinate clicks unless snapshot refs are missing.
5. Follow the feature map under `features/`—do not skip listed entry points by taking a shortcut API call and calling the UI verified.

Feature map index: [features/README.md](features/README.md).

Minimal login drive (see `features/login.md` for the full recipe):

1. Navigate to `/login` and choose `企业管理员`.
2. Fill account `admin@wangjia.ai`, password `admin123`.
3. Click `登录`.
4. Wait until URL is under `/supply` and snapshot shows `概览` (or the redirected page’s title).

## Evidence

Store proofs under:

```text
.cursor/skills/verify-admin-web/artifacts/<RUN_ID>/<feature-id>/
```

`RUN_ID` comes from `state.env` (launch creates it). Required per feature proof:

| Artifact | Purpose |
| --- | --- |
| `01-before.aria.yml` | Snapshot before the primary action |
| `02-after.aria.yml` | Snapshot after the action / resulting state |
| `02-after.png` | Screenshot with brand or page chrome visible (`WANGJIA` / nav) |
| `NOTES.md` | Feature ID, entry URL, actions taken, observable end state |

If `browser_take_screenshot` writes under a system temp `screenshots/` directory, copy the file into the feature artifact folder before cleanup. Cleanup must not delete `artifacts/`.

Proof standards:

- Exercise the real UI path (login form → SPA routes), not internal Pinia setters or test-only endpoints.
- Capture action **and** resulting state (e.g. login click + landed `/supply/admin` with `渲染趋势`).
- Side effects: for mutations (create product/project), re-open list/detail and confirm the row; do not trust a toast alone.
- Mocks only at production boundaries already isolated (external AI/WeChat/Kujiale). Admin CRUD against local Postgres is not mocked.
- Never paste real phones, tokens, or `.env` secrets into `NOTES.md` or screenshots of config pages that show keys.

## Cleanup

```sh
.cursor/skills/verify-admin-web/scripts/cleanup.sh
```

Cleanup:

- Stops only PIDs recorded with `STARTED_*=1` in `state.env`.
- Releases the lock.
- Leaves `artifacts/` untouched.
- Never runs `docker compose ... down` and never `pkill` by process name.

If launch adopted an already-running API/admin (`STARTED_*=0`), cleanup leaves those processes alone.

## Helpers

All scripts are executable and print usage on `--help`:

| Script | Invocation |
| --- | --- |
| Launch | `.cursor/skills/verify-admin-web/scripts/launch.sh` |
| Doctor | `.cursor/skills/verify-admin-web/scripts/doctor.sh` |
| Cleanup | `.cursor/skills/verify-admin-web/scripts/cleanup.sh` |

Shared functions live in `scripts/lib.sh` (sourced by the three helpers).

## Other surfaces (not this skill)

- WeChat miniapp: separate repo `tonycc/wangjia-sh-app`—do not claim miniapp proofs here.
- Pure API/contract checks: use pytest / `check:openapi-drift`; they complement but do not replace this UI skill.
