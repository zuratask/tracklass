# tracklass

GeoVision HTTP alarm receiver (`/SendAlarmData`) with people counting, class schedule cards, live attendance, and saved session rows.

## Run

```bash
python3 app.py
```

Configure optional environment variables (see `gv-receiver.service` example): `GV_RECEIVER_LISTEN`, `GV_RECEIVER_PORT`, `GV_RECEIVER_SCHEDULE_TZ`, and path overrides in `config.py` / `GV_RECEIVER_*_PATH` env names.

### Minimal web UI (v1 auth)

Plain HTML pages (no build step):

- **`/login`** — email/password form; calls **`POST /api/v1/auth/login`**; stores tokens in **`sessionStorage`** for this tab.
- **`/app`** — checks the session with **`GET /api/v1/poll`** (Bearer), with one automatic **`POST /api/v1/auth/refresh`** retry on **401**; header shows email and role; **Log out** calls **`POST /api/v1/auth/logout`** then clears storage. **Change password** submits **`POST /api/v1/auth/change-password`** (current + new password); on success the server revokes **all** tokens for that user and the UI sends you to **`/login`** to sign in again. **Live** poll snapshot, **Classes** (list/create/delete via **`/api/v1/class`**), and **Attendance** (start/end via **`/api/v1/attendance`**, optional class link) use the same Bearer flow; **`instructor`** and **`admin`** get controls, **`viewer`** is read-only. If **`GV_RECEIVER_MUTATION_TOKEN`** is set, the page embeds it for browser POSTs (same idea as **`/`**). **`admin`** also gets **Users** (**`/api/v1/admin/users`**) and an **Audit log** viewer (**`GET /api/v1/admin/audit`**, append-only events in the auth SQLite file — no passwords or token values).

The legacy operator dashboard at **`/`** is unchanged (still uses **`/api/poll`** etc. without Bearer).

## Versioned JSON API (`/api/v1`)

For **new** web or mobile clients, prefer the versioned routes documented in **`docs/API_V1.md`**: same behavior as `/api/poll`, `/api/class`, and `/api/attendance`, with a consistent **`{ ok, data | error, meta }`** JSON envelope. Legacy `/api/*` URLs remain supported unchanged.

### User accounts (incremental)

- **Storage:** SQLite file **`auth.db`** by default (same directory rules as `state.json`; override with **`GV_RECEIVER_AUTH_DB_PATH`**). The same file holds an append-only **`audit_events`** table for accountability (successful v1 logins/logouts, password changes, login rate-limit blocks, admin user changes, and successful v1 class/attendance mutations — no passwords or raw tokens).
- **Login:** `POST /api/v1/auth/login` with JSON `email` and `password` returns opaque **access** and **refresh** tokens (see **`docs/API_V1.md`**). Token hashes are stored in SQLite; passwords use **scrypt** (`auth_password.py`).
- **Bootstrap (no UI yet):** create the first user from a shell on the server, e.g.  
  `python3 -c "import auth_service; auth_service.create_user('you@example.com', 'choose-a-strong-password')"`
- **TTL env (optional):** `GV_RECEIVER_ACCESS_TOKEN_TTL_SEC` (default `900`), `GV_RECEIVER_REFRESH_TOKEN_TTL_SEC` (default 30 days in seconds).
- **Login rate limits (optional):** in-process sliding window on **`POST /api/v1/auth/login`** only — counts **`invalid_credentials`** per client IP and per email. Env: **`GV_RECEIVER_LOGIN_RATE_LIMIT_WINDOW_SEC`** (default **900**), **`GV_RECEIVER_LOGIN_RATE_LIMIT_MAX_FAILED_PER_IP`** (default **25**), **`GV_RECEIVER_LOGIN_RATE_LIMIT_MAX_FAILED_PER_EMAIL`** (default **10**). Set a max to **0** to disable that bucket. When limited, **HTTP 429** with **`error.code`** **`too_many_attempts`** and **`meta.retry_after_seconds`**. A successful login clears both buckets for that IP + email. See **`docs/API_V1.md`**.
- **Bearer auth:** `GET /api/v1/poll`, `POST /api/v1/class`, and `POST /api/v1/attendance` require **`Authorization: Bearer <access_token>`** from login. Roles: **`viewer`** may read poll only; **`instructor`** and **`admin`** may call class + attendance v1 POSTs. If **`GV_RECEIVER_MUTATION_TOKEN`** is set, the mutation header is still required on those POSTs.
- **Admin API:** with an **`admin`** access token, call **`GET /api/v1/admin/users`**, **`POST /api/v1/admin/users`** (create), **`POST /api/v1/admin/users/{id}/disable`**, **`…/enable`**, **`…/role`**, and read-only **`GET /api/v1/admin/audit`** (optional **`?limit=`**). Details and error codes are in **`docs/API_V1.md`**.
- **Refresh / logout:** `POST /api/v1/auth/refresh` and `POST /api/v1/auth/logout` with JSON `{"refresh_token":"…"}` (see **`docs/API_V1.md`**). Tokens are grouped by **`session_id`** in SQLite for clean rotation and revocation.
- **Change password (signed-in):** `POST /api/v1/auth/change-password` with Bearer and JSON `current_password` / `new_password` (min length 8; must differ from the current password). On success the stored hash is replaced and **every** auth token for that user is revoked — re-login everywhere. See **`docs/API_V1.md`**.
- **Not implemented yet:** password reset by email, self-service registration, admin dashboard UI, per-resource ACL — see **`docs/API_V1.md`**.

## Security (small self-hosted deployment)

This service is meant for a **trusted network** (e.g. gym LAN). Versioned **`/api/v1`** clients use SQLite-backed **user accounts** (see above); legacy camera and dashboard paths do not require those accounts unless you add a v1 client in front.

- **Exposure:** Prefer binding to `127.0.0.1` and putting a **reverse proxy** (nginx, Caddy, etc.) in front for TLS and access control, or keep `GV_RECEIVER_LISTEN` on a private LAN only. Do not port-forward the receiver to the public internet without extra controls.
- **Mutating routes:** `POST /api/class` changes stored class cards. `POST /api/attendance` starts or stops attendance (JSON body `{"action":"start"|"end"}`; optional `"class_id"` when starting from a class card). `POST /SendAlarmData` updates counters from the camera.
- **Deprecated (still supported):** `GET /?attendance=start|end` with optional `class_id` performs the same attendance mutations and redirects to `/`. Prefer **`POST /api/attendance`** so crawlers and caches cannot trigger state changes. The GET path may be removed in a future release.
- **Optional shared secret (dashboard JSON APIs):** Set `GV_RECEIVER_MUTATION_TOKEN` to a long random string. When set, `POST /api/class`, `POST /api/attendance`, `POST /api/v1/class`, and `POST /api/v1/attendance` require header `X-GV-Receiver-Mutation-Token` with the same value. The dashboard page embeds the token in a `<meta>` tag so in-browser actions keep working for operators who can load the page (anyone who can load the page can use the token—this is **LAN trust**, not public multi-tenant security). When the env var is **unset** (default), no header is required—**backward compatible** with existing installs. Deprecated `GET /?attendance=…` does **not** check this token (legacy); migrate to POST if you rely on the token.
- **Camera POSTs** (`/SendAlarmData`) do **not** use the mutation token (most cameras cannot send custom headers). Restrict them with **firewall / VLAN / proxy** to camera IPs only.

## Camera

Point the device HTTP notification URL to:

`http://<host>:8765/SendAlarmData`
