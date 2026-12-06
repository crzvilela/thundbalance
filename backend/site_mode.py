"""The "site mode" switch (docs/SITE_MODE.md): `landing` (only the public landing page and the administrator) or `full` (everything).

Nothing is deleted in either mode: the switch only decides what the server answers and what the background jobs do.

* The mode: the variable SITE_MODE when it says landing / full (emergency override: it wins over the panel), else the value kept in
  site_settings (key `site_mode`), else `landing` (the default when nothing is set).
* In landing mode a middleware (main.py) answers the SAME generic 404 as for a route that does not exist, with or without a token, to every
  address that is not in ALLOWED. The decision is made here, in one place: allowed().
* GET /site-mode (public, short cache) gives {"mode": ...} and nothing else. The panel changes it in "Modo del sitio" (audited).
"""
import logging
import os
import re
import threading
import time

from database import get_connection

logger = logging.getLogger("thundbalance.site_mode")

KEY = "site_mode"
ENV = "SITE_MODE"
MODES = ("landing", "full")
DEFAULT = "landing"
CACHE_SECONDS = 5

# --- what landing mode lets through -----------------------------------------------------------------------------------------------
# The public landing page, the contact form with its anti-robot check, the monitoring, the entry of the administrator, and the links with a
# token that were already sent by e-mail (a trial session confirmation, the answer to a change of date).
ALLOWED_EXACT = {
    "/", "/health", "/health/ready", "/site-mode", "/route-check", "/admin-entry/login", "/challenge", "/client-errors/report",
    "/contact-messages", "/legal", "/pricing", "/features", "/trainers", "/me/roles", "/training-videos",
}
ALLOWED_PREFIXES = (
    "/admin/",                                   # the panel (its own shield answers a 404 to everybody but the administrator)
    "/landing-page/",                            # the published content (public) and the editor (administrator)
    "/uploads/",
    "/training-videos/",                         # the administrator's videos page
    "/reschedule-response/",                     # links with a token that were already sent by e-mail
    "/trial-sessions/confirmation/",
)
# Routes the administrator's panel uses that are public in full mode (free hours): in landing mode only with the administrator's token.
ADMIN_ONLY_PREFIXES = ("/available-trainers", "/pack-availability", "/schedule", "/trainer/")

_lock = threading.Lock()
_cache = {"value": None, "until": 0.0}


def _from_env():
    value = os.getenv(ENV, "").strip().strip("'\"").strip().lower()
    return value if value in MODES else None


def _read():
    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("CREATE TABLE IF NOT EXISTS site_settings (key TEXT PRIMARY KEY, value TEXT, updated_at TIMESTAMP NOT NULL DEFAULT NOW())")
            cursor.execute("SELECT value FROM site_settings WHERE key = %s", (KEY,))
            row = cursor.fetchone()
            conn.commit()
            return row[0] if row and row[0] in MODES else None
        finally:
            conn.close()
    except Exception as problem:  # noqa: BLE001
        logger.warning("the site mode could not be read (%s): the default applies", type(problem).__name__)
        return None


def mode():
    """The mode now: SITE_MODE, else the saved one (read at most every few seconds), else the default."""
    forced = _from_env()
    if forced:
        return forced
    now = time.monotonic()
    with _lock:
        if _cache["until"] > now:
            return _cache["value"] or DEFAULT
    saved = _read()
    with _lock:
        _cache.update(value=saved, until=time.monotonic() + CACHE_SECONDS)
    return saved or DEFAULT


def is_landing():
    return mode() == "landing"


def from_environment():
    """True when SITE_MODE decides (the panel can not change it then)."""
    return _from_env() is not None


def set_mode(value):
    """Saves the mode (idempotent). Raises ValueError for any other value."""
    if value not in MODES:
        raise ValueError("mode")
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("CREATE TABLE IF NOT EXISTS site_settings (key TEXT PRIMARY KEY, value TEXT, updated_at TIMESTAMP NOT NULL DEFAULT NOW())")
        cursor.execute(
            "INSERT INTO site_settings (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()",
            (KEY, value),
        )
        conn.commit()
    finally:
        conn.close()
    forget()


def forget():
    with _lock:
        _cache.update(value=None, until=0.0)


def allowed(path, method="GET", is_admin=lambda: False):
    """May this request pass in landing mode? Everything else is a 404. `is_admin` is asked only for ADMIN_ONLY_PREFIXES."""
    if method == "OPTIONS":
        return True                               # the browser's preflight: the CORS layer answers it
    clean = path.rstrip("/") or "/"
    if clean in ALLOWED_EXACT:
        if clean == "/contact-messages":
            return method == "POST"
        return True
    if any(path.startswith(prefix) for prefix in ALLOWED_PREFIXES) or path in ("/admin", "/uploads"):
        return True
    if any(re.match(rf"^{re.escape(prefix)}(/|$)", path) or path.startswith(prefix) for prefix in ADMIN_ONLY_PREFIXES):
        return bool(is_admin())
    return False


def register_site_mode_routes(app, require_admin):
    from fastapi import Depends, Response
    from pydantic import BaseModel, ConfigDict

    from client_lifecycle import audit

    class ModeBody(BaseModel):
        model_config = ConfigDict(extra="forbid", str_max_length=20)
        mode: str

    class PublicMode(BaseModel):
        mode: str                                     # the only thing the public answer carries

    @app.get("/site-mode", response_model=PublicMode)
    def public_mode(response: Response):
        response.headers["Cache-Control"] = "public, max-age=10"
        return {"mode": mode()}

    @app.get("/admin/settings/site-mode")
    def admin_mode(claims=Depends(require_admin)):
        return {"mode": mode(), "from_environment": from_environment(), "default": DEFAULT}

    @app.post("/admin/settings/site-mode")
    def change_mode(body: ModeBody, claims=Depends(require_admin)):
        from api_guard import error
        if from_environment():
            raise error(409, "mode_from_env", "El modo lo fija la variable SITE_MODE del servidor: cámbiala allí. / The mode is set by the server variable SITE_MODE: change it there.")
        if body.mode not in MODES:
            raise error(422, "invalid", "Modo no válido. / Invalid mode.")
        before = mode()
        set_mode(body.mode)
        audit({"sub": str((claims or {}).get("sub") or "")[:8]}, "site_mode", None, "ok", detail=f"{before}->{body.mode}")
        return {"mode": mode(), "from_environment": False, "default": DEFAULT}
