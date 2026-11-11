# Login

`/login` asks for a role first. Choosing「企业管理员」opens `/login/tenant-admin`, where the seed admin enters email and password, receives a supply-web session, and lands in the supply shell. Invalid credentials show an inline error without exposing tokens. The platform entry is not listed here.

## Sub-features

- `login-redirect-guest` sends unauthenticated `/` visitors to `/login`.
- `login-success` authenticates the seed account and opens `/supply`.
- `login-failure` shows an error for wrong passwords.
- `login-platform-entry` uses `/login/platform` for the platform-admin-web client. `/platform/login` redirects there.

## How to get to it (user POV)

- Open `http://127.0.0.1:5173/` while logged out (redirects to `/login`).
- Open `http://127.0.0.1:5173/login` directly.
- Open `http://127.0.0.1:5173/login/platform` for the platform entry. `/platform/login` redirects there.

## Driving it with cursor-ide-browser

Preconditions:

- `doctor.sh` passed.
- Browser tab storage for `http://127.0.0.1:5173` cleared (no leftover tokens).
- Seed account `admin@wangjia.ai` / `admin123` works via doctor’s login probe.

- **Guest redirect.** Navigate to `http://127.0.0.1:5173/`. URL becomes `/login`. The heading shows `WANGJIA AI` and the page offers `企业管理员`、`项目运营`、`供应商`.
- **Choose role.** Click `企业管理员`. URL becomes `/login/tenant-admin` and the subtitle shows `企业管理员登录`.
- **Before snapshot.** Capture `artifacts/<RUN_ID>/login/01-before.aria.yml` on the login form.
- **Fill account.** Type into the field with placeholder `邮箱或手机号` the value `admin@wangjia.ai`.
- **Fill password.** Type into the field with placeholder `输入密码` the value `admin123`.
- **Submit.** Click the button named `登录`.
- **Success state.** URL is under `/supply` (typically `/supply/admin`). Snapshot shows nav item `概览` and page chrome for the supply layout.
- **Failure path.** Clear storage, return to `/login`, choose `企业管理员`, and submit `admin@wangjia.ai` with password `definitely-wrong`. An error alert appears; URL stays `/login/tenant-admin`; no access token is visible in the page text.
- **Proof.** Save `02-after.aria.yml` and `02-after.png` on the successful `/supply` landing. Write `NOTES.md` with feature id `login` and the final URL.

## Gotchas

- Login account is email (`admin@wangjia.ai`), not the env username alone. `${USERNAME}@internal` only works if that admin was seeded from `.env`.
- Multi-tenant accounts may hit `/select-tenant` (`选择租户`). The default seed has a single tenant and should skip that screen; if it appears, choose `系统默认租户` before asserting `/supply`.
- 种子管理员同时拥有企业管理员和项目运营角色。从「企业管理员」或「项目运营」进入。「供应商」会拒绝这个账号。
- Element Plus password inputs may use `type=password`; prefer placeholder/`登录账号` labels over role-only queries.
- Do not screenshot the config pages that display provider secrets during this feature.
