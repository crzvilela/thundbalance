# API limits, error shape and the administrator

`backend/api_models.py`, `backend/api_guard.py`, `require_admin` in `backend/main.py`.

## Request bodies

* Every request model inherits `api_models.In`: **a field the model does not declare is a 422**, and every text is capped (2000 characters
  unless the field has its own size: names 120, e-mails 254, notes 1000, the contact message 3000, short texts 200, addresses / links 500,
  fixed words 40, dates 10, hours 5). Numbers have ranges (ids from 1, sessions per week 1 to 7, lists of at most 7 days, 20 recipients,
  1000 ids). The limits are never below what the site lets people type; the server's own checks still run and give their clearer codes.
* The landing content and the panel settings are free-form on purpose and keep their own limits (`landing_limits.py`, `admin_ui_settings.py`).
* **Any body over 1 MB is a 413** `payload_too_large`, from the `Content-Length` or, without it (chunks), as soon as the bytes read pass the
  limit. The uploads have their own limits: landing images and the profile photo 15 MB (`images.py`), videos 300 MB.

## Pace of the clients' writes

The writes of a signed-in person (`/client-requests`, `/users`, `/profile/{id}` and its photo, every `/me/...` write, the inbox) are limited
**per account and per address**, in the database (`rate_limit_hits`: the same for every instance and kept across restarts; old rows go with
the daily job). Over the limit: **429** `rate_limited` with `Retry-After`. Defaults (10 minutes): 60 per account, 150 per address, 120 inbox
marks per account (`CLIENT_WRITE_LIMIT`, `CLIENT_WRITE_IP_LIMIT`, `INBOX_WRITE_LIMIT`). The public availability routes
(`/available-trainers`, `/pack-availability`) use the same shared limiter (`AVAILABILITY_RATE_LIMIT` per minute per address).

## One error shape

Every error answers `{"detail": {"code": "...", "message": "...", ...}}`, the HTTP status unchanged. A route that raises a plain text gets a
code from its status (`bad_request`, `unauthorized`, `forbidden`, `missing`, `conflict`, `invalid`, `rate_limited`, `unavailable`...; a
path that does not exist is `not_found`). A body that does not match its model: `validation_error` with `fields` (where and what kind of
problem, never the value). New code raises `api_guard.error(status, code, message)`. The site reads it with `src/utils/apiError.js`: a known
code is shown in the visitor's language (ES / EN / CA), otherwise the server's message.

## The administrator (ADMIN_EMAIL is required)

* `ADMIN_EMAIL` **must** be set on the server: there is no address in the code. Without it **nobody** is the administrator (the panel is a
  404 for everybody) and the server logs a warning at start.
* The administrator's login must have a **verified e-mail** (a Google account always does; an e-mail / password account must have clicked
  the verification link).
* The site asks the server who the administrator is (`GET /me/roles`, `is_admin`); `VITE_ADMIN_EMAIL` is only an optional fallback.
