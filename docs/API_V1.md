# tracklass — Versioned JSON API (`/api/v1`)

This document describes the **parallel** versioned HTTP JSON surface. Behavior matches the legacy `/api/*` routes; only the **URL**, **response envelope**, and some **error JSON shapes** differ.

- **Legacy (unchanged):** `GET /api/poll`, `POST /api/class`, `POST /api/attendance`
- **Versioned:** `GET /api/v1/poll`, `POST /api/v1/class`, `POST /api/v1/attendance`, `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `POST /api/v1/auth/change-password`, admin APIs under **`/api/v1/admin/users`** and **`GET /api/v1/admin/audit`** (see below)

Implementation references: `api.py` (`ROUTE_V1_*`, `V1_ROUTE_TABLE`, `v1_success`, `v1_error`, `v1_poll_response`, `v1_response_from_*`, `post_v1_auth_*`, `dispatch_v1_admin_users`, `dispatch_v1_admin_audit`), `auth_service.py`, `login_rate_limit.py`, `audit_log.py`, `auth_db.py` (`audit_events` table), `app.py` / `handlers.py` dispatch.

**User auth:** Login issues opaque **access** and **refresh** tokens (stored hashed in SQLite) with a shared **`session_id`** per pair. **`POST /api/v1/auth/refresh`** rotates both tokens for that session; **`POST /api/v1/auth/logout`** revokes the session. **`POST /api/v1/auth/change-password`** updates the user’s scrypt password hash and revokes **all** tokens for that user (see below). **`GET /api/v1/poll`**, **`POST /api/v1/class`**, **`POST /api/v1/attendance`**, **`GET /api/v1/admin/users`**, **`POST /api/v1/admin/users`**, and **`GET /api/v1/admin/audit`** require **`Authorization: Bearer <access_token>`** (admin-only for the admin routes). The public auth JSON endpoints (**login**, **refresh**, **logout** only) stay unauthenticated (no Bearer).

---

## Common conventions

| Item | Value |
|------|--------|
| Base URL | Same host/port as the receiver (e.g. `http://127.0.0.1:8765`) |
| `Content-Type` (JSON responses) | `application/json; charset=utf-8` |
| `Cache-Control` | `no-store` on JSON responses |
| JSON encoding | Compact UTF-8 (same as legacy) |

### Success envelope

```json
{
  "ok": true,
  "data": { },
  "meta": { "api_version": "1" }
}
```

The **`data`** object holds route-specific payload (see below).

### Error envelope (v1 JSON body)

```json
{
  "ok": false,
  "error": { "code": "snake_case_reason", "message": "optional human text" },
  "meta": { "api_version": "1" }
}
```

The **`message`** field is omitted when empty; some routes set it (for example **`invalid_request`** on admin user create).

### Mutation token (`GV_RECEIVER_MUTATION_TOKEN`)

When the environment variable **`GV_RECEIVER_MUTATION_TOKEN`** is set to a non-empty string:

- **`POST /api/v1/class`** and **`POST /api/v1/attendance`** require header:
  - **`X-GV-Receiver-Mutation-Token`**: exact same value as the env var (constant-time compare on the server).
- If the header is missing or wrong: **HTTP 403** with a v1 error body, e.g.:

```json
{
  "ok": false,
  "error": { "code": "forbidden" },
  "meta": { "api_version": "1" }
}
```

When the env var is **unset**, no mutation header is required (backward compatible).

**`GET /api/v1/poll`** does not use the mutation token, but it **does** require a **Bearer access token** (see Bearer section).

### Bearer access token (protected `/api/v1` routes)

Except the public auth JSON endpoints (**`POST /api/v1/auth/login`**, **`POST /api/v1/auth/refresh`**, **`POST /api/v1/auth/logout`** — not **`change-password`**), the versioned routes in this document expect:

```http
Authorization: Bearer <access_token>
```

The `<access_token>` is the string returned from **`POST /api/v1/auth/login`** (`data.access_token`). The server looks up **SHA-256(access_token)** in **`auth_tokens`** with `kind = 'access'`, checks **not revoked**, **not past `expires_at`**, and that the user is **active** with a known **role** (`viewer`, `instructor`, or `admin`).

| `error.code` | Typical HTTP | Meaning |
|----------------|-------------|---------|
| `missing_bearer_token` | **401** | No `Authorization` header or empty Bearer token |
| `invalid_authorization` | **401** | Header is not `Bearer …` |
| `invalid_token` | **401** | Unknown / revoked token or bad expiry data |
| `token_expired` | **401** | Access row found but past `expires_at` |
| `account_disabled` | **403** | User `is_active` is false |
| `forbidden` | **403** | Role not allowed for this route (e.g. `viewer` on class/attendance POST), non-**`admin`** caller on **`/api/v1/admin/users`** or **`GET /api/v1/admin/audit`**, or user role string in DB is not one of the three known roles |

**Role rules (minimal):**

- **`GET /api/v1/poll`:** `viewer`, `instructor`, and `admin` may read.
- **`POST /api/v1/class`** and **`POST /api/v1/attendance`:** only **`instructor`** and **`admin`**.  
  If **`GV_RECEIVER_MUTATION_TOKEN`** is set, **`X-GV-Receiver-Mutation-Token`** is still required **after** Bearer auth succeeds (unchanged from before).
- **`/api/v1/admin/users`*** (list, create, disable, enable, role) and **`GET /api/v1/admin/audit`**: only **`admin`** (see [Admin user management](#admin-user-management) and [Admin audit log](#admin-audit-log) below).

### Request body size

For **`POST /api/v1/class`** and **`POST /api/v1/attendance`**, the server rejects oversized bodies with **HTTP 413** using the default handler (not necessarily a JSON envelope). Limit is `config.MAX_CLASS_POST_BYTES` (currently **65536** bytes).

For **`POST /api/v1/auth/login`**, **`POST /api/v1/auth/refresh`**, **`POST /api/v1/auth/logout`**, and **`POST /api/v1/auth/change-password`**, the body limit is **`MAX_AUTH_LOGIN_POST_BYTES`** (currently **8192** bytes). Only **`POST /api/v1/auth/login`** applies login rate limits.

For **`POST`** under **`/api/v1/admin/users`**, the server uses the same body cap as class/attendance (**`MAX_CLASS_POST_BYTES`**, currently **65536** bytes).

### Auth database (`GV_RECEIVER_AUTH_DB_PATH`)

User rows and issued token **hashes** live in a **separate SQLite file** (default `auth.db` next to `state.json` under the data directory, overridable with **`GV_RECEIVER_AUTH_DB_PATH`**). Passwords use **scrypt** (`auth_password.py`); opaque tokens use **SHA-256** hex of the bearer string in table **`auth_tokens`**.

Token TTLs (seconds), overridable by environment:

| Variable | Default |
|----------|---------|
| `GV_RECEIVER_ACCESS_TOKEN_TTL_SEC` | `900` (15 minutes) |
| `GV_RECEIVER_REFRESH_TOKEN_TTL_SEC` | `2592000` (30 days) |

---

## `POST /api/v1/auth/login`

| | |
|--|--|
| **Method** | `POST` |
| **Path** | `/api/v1/auth/login` |
| **Headers** | `Content-Type: application/json` |
| **Mutation token** | **Not** used (login is unauthenticated). |

Creates two rows in **`auth_tokens`** (`kind` = `access` and `refresh`) with **hashed** token values and the same **`session_id`**. The plaintext **`access_token`** is sent as **`Authorization: Bearer …`** on protected routes; use **`POST /api/v1/auth/refresh`** to obtain a new pair before access expires, and **`POST /api/v1/auth/logout`** to revoke the session.

**Brute-force throttling (this route only):** failed sign-ins (**`invalid_credentials`**) are counted in memory per **client IP** and per **normalized email** inside a sliding time window. If either limit is exceeded, the server responds with **HTTP 429** and **`error.code`** = **`too_many_attempts`**, and **`meta.retry_after_seconds`** hints how long to wait (whole seconds, ceiling of time until the oldest failure in the triggering bucket ages out). A successful login clears both counters for that IP and email. Limits are configurable via environment variables (see **`README.md`** / `config.py`). Optional audit row **`login_rate_limited`** records the event (no password, no raw token; **`details`** may include **`retry_after_seconds`** only).

### Request body

```json
{
  "email": "coach@example.com",
  "password": "plain-text-password"
}
```

`email` is matched case-insensitively (stored normalized to lower-case).

### Success response (**HTTP 200**)

```json
{
  "ok": true,
  "data": {
    "access_token": "<opaque-urlsafe-string>",
    "refresh_token": "<opaque-urlsafe-string>",
    "token_type": "Bearer",
    "expires_in": 900,
    "user": {
      "id": 1,
      "email": "coach@example.com",
      "role": "instructor"
    }
  },
  "meta": { "api_version": "1" }
}
```

`expires_in` matches `GV_RECEIVER_ACCESS_TOKEN_TTL_SEC` when unset.

### Error responses

| Condition | HTTP | `error.code` |
|-----------|------|----------------|
| Missing email or password | **200** | `email_and_password_required` |
| Invalid JSON / not a JSON object | **200** | `bad_json` |
| Unknown email, wrong password, or inactive user | **401** | `invalid_credentials` |
| Too many failed attempts for this IP or email (sliding window) | **429** | `too_many_attempts` |

**`too_many_attempts`:** JSON **`meta`** includes **`retry_after_seconds`** (integer ≥ 1). Other routes are unaffected.

---

## `POST /api/v1/auth/refresh`

| | |
|--|--|
| **Method** | `POST` |
| **Path** | `/api/v1/auth/refresh` |
| **Headers** | `Content-Type: application/json` |
| **Body** | `{"refresh_token": "<plaintext from login or prior refresh>"}` |

Validates the refresh token (**hash**, **not revoked**, **before `expires_at`**), user **active**, and role in the known set. Then **revokes** the whole session (all `auth_tokens` rows with the same `session_id`; legacy rows with empty `session_id` revoke that refresh row plus all active access tokens for the user). Inserts a **new** access + refresh pair (new `session_id`) — **refresh token rotation**.

### Success (**HTTP 200**)

Same shape as login success (`access_token`, `refresh_token`, `token_type`, `expires_in`, `user`).

### Errors

| Condition | HTTP | `error.code` |
|-----------|------|--------------|
| Missing `refresh_token` | **200** | `refresh_token_required` |
| Bad JSON | **200** | `bad_json` |
| Unknown refresh hash | **401** | `invalid_refresh_token` |
| Revoked refresh | **401** | `refresh_token_revoked` |
| Past `expires_at` | **401** | `refresh_token_expired` |
| Inactive user | **403** | `account_disabled` |
| Unknown user role string | **403** | `forbidden` |

---

## `POST /api/v1/auth/logout`

| | |
|--|--|
| **Method** | `POST` |
| **Path** | `/api/v1/auth/logout` |
| **Headers** | `Content-Type: application/json` |
| **Body** | `{"refresh_token": "<plaintext refresh>"}` |

Looks up the refresh row by hash. If not revoked, applies the **same session revocation rules** as refresh (revoke `session_id` group, or legacy single refresh + all user access tokens). Does **not** require the refresh to be unexpired (so clients can clear server state after expiry).

### Success (**HTTP 200**)

```json
{
  "ok": true,
  "data": { "logged_out": true },
  "meta": { "api_version": "1" }
}
```

### Errors

| Condition | HTTP | `error.code` |
|-----------|------|--------------|
| Missing `refresh_token` | **200** | `refresh_token_required` |
| Bad JSON | **200** | `bad_json` |
| Unknown refresh hash | **401** | `invalid_refresh_token` |
| Already revoked | **401** | `refresh_token_revoked` |

---

## `POST /api/v1/auth/change-password`

| | |
|--|--|
| **Method** | `POST` |
| **Path** | `/api/v1/auth/change-password` |
| **Headers** | **`Authorization: Bearer <access_token>`**, `Content-Type: application/json` |
| **Mutation token** | **Not** used. |

The authenticated user updates their own password. The server verifies **`current_password`** against the stored scrypt hash, validates **`new_password`**, writes a **new** scrypt hash, then **revokes every row** in **`auth_tokens`** for this **`user_id`** (all devices and tabs — including the access token used for this request). Clients should **discard** stored tokens and **log in again** with the new password.

An append-only audit row is written with action **`password_changed`** (no password or token values in the audit payload).

### Request body

```json
{
  "current_password": "existing-plaintext",
  "new_password": "new-plaintext"
}
```

### Success (**HTTP 200**)

```json
{
  "ok": true,
  "data": {
    "password_changed": true,
    "all_sessions_revoked": true
  },
  "meta": { "api_version": "1" }
}
```

### Errors

| Condition | HTTP | `error.code` |
|-----------|------|--------------|
| Missing / invalid Bearer (see Bearer table) | **401** | e.g. `missing_bearer_token`, `invalid_token` |
| Missing `current_password` | **200** | `current_password_required` |
| Missing `new_password` | **200** | `new_password_required` |
| `new_password` shorter than 8 characters | **200** | `new_password_too_short` |
| New password equals current (plaintext) | **200** | `new_password_must_differ` |
| Current password does not verify | **200** | `invalid_current_password` |
| User row missing (defensive) | **404** | `user_not_found` |
| Bad JSON / not a JSON object | **200** | `bad_json` |
| Inactive user | **403** | `account_disabled` |

---

## Admin user management

These routes manage rows in the same SQLite **`users`** table used by login. Responses never include **`password_hash`** or token hashes.

| Route | Method | Purpose |
|-------|--------|---------|
| `/api/v1/admin/users` | **GET** | List all users (public fields only). |
| `/api/v1/admin/users` | **POST** | Create a user (plaintext password in body; stored with scrypt). |
| `/api/v1/admin/users/{id}/disable` | **POST** | Set **`is_active`** false; revokes all tokens for that user. |
| `/api/v1/admin/users/{id}/enable` | **POST** | Set **`is_active`** true. |
| `/api/v1/admin/users/{id}/role` | **POST** | Change role (`viewer`, `instructor`, or `admin`). |

**Headers (all):** **`Authorization: Bearer <access_token>`** where the resolved user has **`role`** = **`admin`**. **`Content-Type: application/json`** on **POST** bodies. Admin routes do **not** use the mutation token.

**User object** in JSON (list items and **`data.user`**): **`id`**, **`email`**, **`role`**, **`is_active`**, **`created_at`** (ISO string).

### `GET /api/v1/admin/users`

**Success (HTTP 200):**

```json
{
  "ok": true,
  "data": {
    "users": [
      {
        "id": 1,
        "email": "admin@example.com",
        "role": "admin",
        "is_active": true,
        "created_at": "2026-04-15T12:00:00+00:00"
      }
    ]
  },
  "meta": { "api_version": "1" }
}
```

### `POST /api/v1/admin/users`

**Body:**

| Field | Required | Notes |
|-------|----------|--------|
| `email` | yes | Normalized to lower-case |
| `password` | yes | Stored with scrypt; never echoed back |
| `role` | no | Default **`instructor`**; must be `viewer`, `instructor`, or `admin` |

**Success (HTTP 200):**

```json
{
  "ok": true,
  "data": {
    "user": {
      "id": 2,
      "email": "new@example.com",
      "role": "instructor",
      "is_active": true,
      "created_at": "2026-04-15T12:05:00+00:00"
    }
  },
  "meta": { "api_version": "1" }
}
```

| Condition | HTTP | `error.code` |
|-----------|------|--------------|
| Missing email or password | **200** | `email_and_password_required` |
| Unknown / invalid `role` string | **200** | `invalid_request` (with **`message`**) |
| Email already exists (unique constraint) | **200** | `email_already_exists` |

### `POST /api/v1/admin/users/{id}/disable` and `…/enable`

Body may be an empty JSON object `{}`.

**Disable:** an admin **cannot** disable their own account (**HTTP 403**, **`cannot_disable_self`**). Unknown **`id`**: **HTTP 404**, **`user_not_found`**.

On disable, all **`auth_tokens`** rows for that user are marked revoked (forces logout).

**Success:** same shape as create — **`data.user`** with updated **`is_active`**.

### `POST /api/v1/admin/users/{id}/role`

**Body:** `{"role": "viewer"}` (or `instructor` / `admin`).

| Condition | HTTP | `error.code` |
|-----------|------|--------------|
| Missing or unknown role | **200** | `invalid_role` |
| Unknown user id | **404** | `user_not_found` |

**Success:** **`data.user`** including new **`role`**.

### Dispatch errors (wrong method or path)

| Condition | HTTP | `error.code` |
|-----------|------|--------------|
| **`GET`** or **`POST`** not allowed on a matched admin path (e.g. **DELETE** on list) | **405** | `method_not_allowed` |
| Path under **`/api/v1/admin/users`** but not one of the patterns above | **404** | `not_found` |

---

## Admin audit log

Append-only **`audit_events`** rows live in the **same SQLite file** as users/tokens (`auth.db` / `GV_RECEIVER_AUTH_DB_PATH`). Each row stores **`created_at`**, optional **`actor_user_id`** / **`actor_email`**, **`action`**, optional **`target_type`** / **`target_id`**, and optional **`details`** (JSON text — never passwords or raw tokens).

Typical **`action`** values include: **`login`**, **`logout`**, **`user_created`**, **`user_disabled`**, **`user_enabled`**, **`user_role_changed`**, **`class_created`**, **`class_deleted`**, **`classes_cleared`**, **`attendance_started`**, **`attendance_ended`**.

### `GET /api/v1/admin/audit`

| | |
|--|--|
| **Method** | `GET` |
| **Path** | `/api/v1/admin/audit` |
| **Query** | Optional **`limit`** (integer, default **100**, max **500**) — newest-first cap. |
| **Headers** | **`Authorization: Bearer <access_token>`** with **`admin`** role |

**Success (HTTP 200):**

```json
{
  "ok": true,
  "data": {
    "events": [
      {
        "id": 12,
        "created_at": "2026-04-15T14:02:01Z",
        "actor_user_id": 1,
        "actor_email": "admin@example.com",
        "action": "login",
        "target_type": "user",
        "target_id": "1",
        "details": null
      }
    ]
  },
  "meta": { "api_version": "1" }
}
```

| Condition | HTTP | `error.code` |
|-----------|------|--------------|
| Non-admin Bearer | **403** | `forbidden` |
| Wrong method (e.g. **POST**) | **405** | `method_not_allowed` |

---

## `GET /api/v1/poll`

| | |
|--|--|
| **Method** | `GET` |
| **Path** | `/api/v1/poll` |
| **Request body** | None |
| **Authorization** | **Required:** `Authorization: Bearer <access_token>` |
| **Mutation token** | Not used |

Returns the **same logical snapshot** as `GET /api/poll`, wrapped in the success envelope: the entire legacy poll object is under **`data`**.

### Success example (truncated)

Shape under `data` matches `_build_poll_state()` / `get_poll_state()` (see `app.py`). Keys typically include: `entry`, `exit`, `stay`, `camera`, `schedule`, `class`, `session`, `debug`, `attendance_saved`, `classes`.

```json
{
  "ok": true,
  "data": {
    "entry": null,
    "exit": null,
    "stay": null,
    "camera": {
      "last_post": null,
      "age_seconds": null,
      "stale": true
    },
    "schedule": { "tz": "UTC", "now": "2026-04-15 12:00:00" },
    "class": { "present": "—", "arrived": "—", "departed": "—" },
    "session": {
      "active": false,
      "started_at": null,
      "auto_schedule": false,
      "linked_to_class": false,
      "class_id": null
    },
    "debug": { "last_post": null, "last_len": 0, "last_parse": null },
    "attendance_saved": [],
    "classes": []
  },
  "meta": { "api_version": "1" }
}
```

Values vary with live state and configuration (`GV_RECEIVER_SCHEDULE_TZ`, etc.).

---

## `POST /api/v1/attendance`

| | |
|--|--|
| **Method** | `POST` |
| **Path** | `/api/v1/attendance` |
| **Headers** | **Required:** `Authorization: Bearer <access_token>`; `Content-Type: application/json`; if mutation token enabled: `X-GV-Receiver-Mutation-Token` |
| **Mutation token** | Same rules as `POST /api/attendance` (after Bearer + role checks) |

Same semantics as **`POST /api/attendance`**: JSON object with **`action`** (`start` or `end`). Optional **`class_id`** (string) when starting a session tied to an existing class card (same rules as legacy).

### Request body examples

**Start (generic session, not tied to a card):**

```json
{ "action": "start" }
```

**Start for a known class card id:**

```json
{ "action": "start", "class_id": "a1b2c3d4e5f67890" }
```

**End:**

```json
{ "action": "end" }
```

### Success response

**HTTP 200**

```json
{
  "ok": true,
  "data": {},
  "meta": { "api_version": "1" }
}
```

`data` is intentionally empty on success (legacy only returned `{"ok": true}`).

### Error responses

| Condition | HTTP | Body (v1 envelope) |
|-----------|------|---------------------|
| Missing/invalid Bearer (see Bearer table) | **401** / **403** | e.g. `missing_bearer_token`, `invalid_token`, `forbidden` (role) |
| Mutation token required but missing/wrong | **403** | `error.code` = `"forbidden"` |
| Body not a JSON object / invalid JSON | **200** | `error.code` = `"bad_json"` |
| Unknown or missing `action` | **200** | `error.code` = `"unknown_action"` |

**`bad_json` example:**

```json
{
  "ok": false,
  "error": { "code": "bad_json" },
  "meta": { "api_version": "1" }
}
```

**`unknown_action` example:**

```json
{
  "ok": false,
  "error": { "code": "unknown_action" },
  "meta": { "api_version": "1" }
}
```

---

## `POST /api/v1/class`

| | |
|--|--|
| **Method** | `POST` |
| **Path** | `/api/v1/class` |
| **Headers** | **Required:** `Authorization: Bearer <access_token>`; `Content-Type: application/json`; if mutation token enabled: `X-GV-Receiver-Mutation-Token` |
| **Mutation token** | Same rules as `POST /api/class` (after Bearer + role checks) |

Same semantics as **`POST /api/class`**. Request body is a JSON object with **`action`** and action-specific fields.

### Actions and request bodies

| `action` | Required fields | Notes |
|----------|-----------------|--------|
| `create` | `name`, `start_time`, `end_time` | Strings; `end_time` must be strictly after `start_time` |
| `delete` | `id` | Class card id to remove |
| `clear_all` | (none) | Removes all class cards |

**Create example:**

```json
{
  "action": "create",
  "name": "Morning HIIT",
  "start_time": "2026-04-15T09:00",
  "end_time": "2026-04-15T10:00"
}
```

**Delete example:**

```json
{ "action": "delete", "id": "a1b2c3d4e5f67890" }
```

**Clear all example:**

```json
{ "action": "clear_all" }
```

### Success response

**HTTP 200** — `data` contains **`classes`**: the full current list after the operation (same as legacy, minus top-level `ok`).

```json
{
  "ok": true,
  "data": {
    "classes": [
      {
        "id": "a1b2c3d4e5f67890",
        "name": "Morning HIIT",
        "start_time": "2026-04-15T09:00",
        "end_time": "2026-04-15T10:00",
        "created_at": "2026-04-15 12:00:00 UTC"
      }
    ]
  },
  "meta": { "api_version": "1" }
}
```

### Error responses (logical)

**HTTP 200** for validation / unknown action (same as legacy class POST). `error.code` is a snake_case string.

| `error.code` | When |
|----------------|------|
| `name_start_and_end_required` | `create` missing `name`, `start_time`, or `end_time` |
| `end_must_be_after_start` | `create` with `start_time >= end_time` |
| `unknown_action` | Missing/unsupported `action` |

**Example:**

```json
{
  "ok": false,
  "error": { "code": "end_must_be_after_start" },
  "meta": { "api_version": "1" }
}
```

### Mutation / parse errors (same as attendance v1)

| Condition | HTTP | `error.code` |
|-----------|------|----------------|
| Missing/invalid Bearer or wrong role (see Bearer table) | **401** / **403** | e.g. `missing_bearer_token`, `invalid_token`, `forbidden` |
| Mutation token required but missing/wrong | **403** | `forbidden` |
| Invalid JSON / not a JSON object | **200** | `bad_json` |

---

## Client checklist (mobile / SPA)

1. Prefer **`/api/v1/*`** for new code; use one parser for the **`ok` + `data` / `error` + `meta`** envelope.
2. Call **`POST /api/v1/auth/login`**, then send **`Authorization: Bearer <access_token>`** on protected routes. Store **`refresh_token`** securely; call **`POST /api/v1/auth/refresh`** with `{"refresh_token":"…"}` to rotate tokens before access expiry, and **`POST /api/v1/auth/logout`** with the same body shape to end the session. **`POST /api/v1/auth/change-password`** with JSON `current_password` / `new_password` revokes **all** sessions for that account on success — clear local tokens and show the login screen.
3. If **`GV_RECEIVER_MUTATION_TOKEN`** may be set, send **`X-GV-Receiver-Mutation-Token`** on **POST** `/api/v1/class` and `/api/v1/attendance` **in addition to** Bearer (mutations require **instructor** or **admin** role).
4. Treat **HTTP 200** with **`ok: false`** as a logical error for class/attendance (same as legacy).
5. **`GET /api/v1/poll`** is suitable for periodic refresh (poll interval is app-defined; dashboard uses ~1s).
6. **Admin-only** user management: **`GET`/`POST /api/v1/admin/users`** and **`POST …/{id}/disable|enable|role`** require a Bearer token for an **`admin`** user; never log or persist passwords from client forms beyond HTTPS transport. **`GET /api/v1/admin/audit`** lists recent audit rows (same **`admin`** Bearer).

---

## Changelog (documentation only)

- Initial version: documents `GET /api/v1/poll`, `POST /api/v1/attendance`, `POST /api/v1/class` as implemented alongside legacy `/api/*`.
- Added **`POST /api/v1/auth/login`**, SQLite auth DB, opaque tokens (hashed at rest).
- Protected **`GET /api/v1/poll`**, **`POST /api/v1/class`**, **`POST /api/v1/attendance`** with **Bearer access tokens** and minimal **role** checks (`viewer` read-only; **`instructor`** / **`admin`** for class + attendance writes).
- **`POST /api/v1/auth/refresh`** and **`POST /api/v1/auth/logout`** with **session-scoped** token rotation / revocation (`session_id` on `auth_tokens`).
- **Admin user management** under **`/api/v1/admin/users`** (list, create, disable, enable, role change); **`admin`** role only; no password or token hashes in JSON.
- **Admin audit log** — **`GET /api/v1/admin/audit`** (read-only); **`audit_events`** table in the auth SQLite file; records logins/logouts, admin user changes, and v1 class/attendance mutations (actor from Bearer).
- **`POST /api/v1/auth/change-password`** — Bearer + current password; replaces scrypt hash; revokes **all** auth tokens for the user; audit **`password_changed`**.
- **Login rate limiting** — in-memory sliding window on **`POST /api/v1/auth/login`** only; **`too_many_attempts`** (**HTTP 429**); optional audit **`login_rate_limited`**.
