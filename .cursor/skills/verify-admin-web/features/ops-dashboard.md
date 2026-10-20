# Ops dashboard

运营概览 shows tenant ops metrics, render trend charts, and recent render jobs / leads. It is the default landing page after supply login.

## Sub-features

- `dashboard-open` loads `/supply/admin` with metric cards and chart panels.
- `dashboard-recent-jobs` shows the `最近渲染任务` table or its empty text.
- `dashboard-recent-leads` shows the `最近线索` table or its empty text.
- `dashboard-nav` reaches the same page from the sidebar label `运营概览`.

## How to get to it (user POV)

- Complete supply login and accept the default redirect to `/supply` → `/supply/admin`.
- Click sidebar `运营概览`.
- Open `http://127.0.0.1:5173/supply/admin` while authenticated.

## Driving it with cursor-ide-browser

Preconditions:

- Logged in as seed admin (see [login.md](./login.md)).
- Doctor still green.

- **Open.** Navigate to `http://127.0.0.1:5173/supply/admin` (or click nav `运营概览`).
- **Before/after.** Snapshot when metric cards and panel titles are visible.
- **Assert panels.** Page contains `渲染趋势`, `任务状态分布`, `最近渲染任务`, and `最近线索`.
- **Empty OK.** Tables may show `暂无渲染任务` / `暂无咨询线索` — that is a valid end state, not a failure.
- **Nav cross-check.** Click `查看全部` under recent jobs; URL becomes `/supply/admin/render-jobs`. Return via sidebar `运营概览`.
- **Proof.** Save ARIA + PNG under `artifacts/<RUN_ID>/ops-dashboard/` showing at least one metric card and the four panel titles.

## Gotchas

- Charts need a short settle time after navigation; wait for `渲染趋势` text, not a fixed sleep alone.
- Permission `analytics:dashboard:read` is required; the seed ops-admin binding includes it. A reduced-role account will fail this feature—report the permission miss, do not soft-skip.
- Do not treat API `GET /api/v1/admin/dashboard/summary` alone as UI proof.
