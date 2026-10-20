# Login

Supply-web login lets a local admin enter email and password on `/login`, receive a session, and land in the supply shell. Invalid credentials show an inline error without exposing tokens.

## Sub-features

- `login-redirect-guest` sends unauthenticated `/` visitors to `/login`.
- `login-success` authenticates the seed account and opens `/supply`.
- `login-failure` shows an error for wrong passwords.
- `login-platform-entry` uses `/platform/login` for the platform-admin-web client when proving platform scope.

## How to get to it (user POV)

- Open `http://127.0.0.1:5173/` while logged out (redirects to `/login`).
- Open `http://127.0.0.1:5173/login` directly.
- Open `http://127.0.0.1:5173/platform/login` for the platform entry.

## Driving it with cursor-ide-browser

Preconditions:

- `doctor.sh` passed.
- Browser tab storage for `http://127.0.0.1:5173` cleared (no leftover tokens).
- Seed account `admin@wangjia.ai` / `admin123` works via doctor’s login probe.

- **Guest redirect.** Navigate to `http://127.0.0.1:5173/`. URL becomes `/login` and the heading shows `WANGJIA AI` with subtitle `AI 装修渲染平台`.
- **Before snapshot.** Capture `artifacts/<RUN_ID>/login/01-before.aria.yml` on the login form.
- **Fill account.** Type into the field with placeholder `邮箱或手机号` the value `admin@wangjia.ai`.
- **Fill password.** Type into the field with placeholder `输入密码` the value `admin123`.
- **Submit.** Click the button named `登录`.
- **Success state.** URL is under `/supply` (typically `/supply/admin`). Snapshot shows nav item `运营概览` and page chrome for the supply layout.
- **Failure path.** Clear storage, return to `/login`, submit `admin@wangjia.ai` with password `definitely-wrong`. An error alert appears; URL stays `/login`; no access token is visible in the page text.
- **Proof.** Save `02-after.aria.yml` and `02-after.png` on the successful `/supply` landing. Write `NOTES.md` with feature id `login` and the final URL.

## Gotchas

- Login account is email (`admin@wangjia.ai`), not the env username alone. `${USERNAME}@internal` only works if that admin was seeded from `.env`.
- Multi-tenant accounts may hit `/select-tenant` (`选择租户`). The default seed has a single tenant and should skip that screen; if it appears, choose `系统默认租户` before asserting `/supply`.
- Element Plus password inputs may use `type=password`; prefer placeholder/`登录账号` labels over role-only queries.
- Do not screenshot the config pages that display provider secrets during this feature.
