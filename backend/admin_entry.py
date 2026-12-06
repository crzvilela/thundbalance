"""The second way into the admin panel (docs/ADMIN_ACCESS.md): the secret path + a password of the panel, no e-mail. It is ADDED to the usual
login (e-mail / Google), which does not change.

* The path is the one of admin_access.py (site_settings, or ADMIN_ENTRY_PATH when it is set: it then wins).
* The password is kept ONLY as an Argon2id hash in `admin_credentials` (one row). Never the password, never in a log, an answer or the audit.
* ADMIN_BOOTSTRAP_PASSWORD (optional): at startup, if its value is NEW (compared with an Argon2id hash of it, never kept in clear), it becomes the
  password. The same value again changes nothing (idempotent), so the admin can change the password in the panel and it stays changed; to recover
  access, put a NEW value in the variable and restart. Only the event is logged.
* POST /admin-entry/login {segment, password, challenge?}: the same generic 401 for a wrong path or a wrong password, compared in constant time
  (the hash is checked even when the path is wrong or no password exists). 5 failures per address in 15 minutes, 10 failures in all in 15 minutes
  lock the entry for EVERYBODY for 15 minutes (429 + Retry-After). From the second attempt after a failure the anti-robot challenge (challenge.py)
  is required. A short fixed pause after every failure. On success: a Firebase custom token for the administrator's uid (looked up from
  ADMIN_EMAIL with the Admin SDK); the browser signs in with it (signInWithCustomToken).
* require_admin accepts such a login ONLY for that uid and only with the claim this module puts in the token (custom_login_ok).
"""
import hashlib
import hmac
import logging
import os
import re
import threading
import time

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import admin_access
import admin_emails
import challenge
import firebase_accounts
import web_safety
from api_guard import error
from api_models import Challenge, In, Short
from database import get_connection

logger = logging.getLogger("thundbalance.admin_entry")

ENV_BOOTSTRAP = "ADMIN_BOOTSTRAP_PASSWORD"
MIN_LENGTH = 16
MAX_LENGTH = 128
WINDOW_SECONDS = 900                 # 15 minutes
IP_FAILURES = 5                      # per address in the window
GLOBAL_FAILURES = 10                 # in all in the window: then everybody waits LOCK_SECONDS
LOCK_SECONDS = 900
FAIL_DELAY_SECONDS = 1.0             # the fixed pause after a failure
CLAIM = "tb_entry"                   # the developer claim of the custom token (require_admin looks for it)
AUDIT_ACTIONS = ("admin_entry_login", "admin_entry_lock", "admin_password_change", "admin_password_bootstrap")

IP_FAILS = web_safety.SharedRateLimit("admin_entry_ip", IP_FAILURES, WINDOW_SECONDS)
ALL_FAILS = web_safety.SharedRateLimit("admin_entry_all", GLOBAL_FAILURES, WINDOW_SECONDS)
LOCKED = web_safety.SharedRateLimit("admin_entry_lock", 10 ** 9, LOCK_SECONDS)          # one hit = the entry is closed for everybody
CHANGE_FAILS = web_safety.SharedRateLimit("admin_password_change", 5, WINDOW_SECONDS)

# Argon2id with the OWASP parameters (19 MiB, 2 passes): about 50 ms here, little memory for the 512 MB server
HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)

# passwords and words that are refused whatever is around them (lower case, without digits and symbols at the ends)
COMMON = {
    "password", "passw0rd", "contraseña", "contrasena", "qwerty", "qwertyuiop", "asdfghjkl", "zxcvbnm", "letmein", "welcome", "iloveyou",
    "admin", "administrator", "administrador", "thundbalance", "dragon", "monkey", "football", "baseball", "superman", "batman", "master",
    "sunshine", "princess", "trustno1", "abc123", "abcdef", "abcdefgh", "abcdefghijklmnop", "123456", "1234567890", "12345678901234567890",
    "0123456789", "000000", "111111", "123123", "654321", "secret", "changeme", "default", "barcelona", "madrid", "espana", "spain",
}
SEQUENCES = ("0123456789012345678901234567890", "abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqrstuvwxyz", "qwertyuiopasdfghjklzxcvbnm")

_ready = False
_dummy_hash = None
_lock = threading.Lock()
_uid_cache = {"email": None, "uid": None, "until": 0.0}


# ----------------------------------------------------------------------------------------------------------------------------- storage
def ensure_table():
    global _ready
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS admin_credentials (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                password_hash TEXT NOT NULL,
                bootstrap_hash TEXT,
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
        conn.commit()
    finally:
        conn.close()
    _ready = True


def _row():
    if not _ready:
        ensure_table()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT password_hash, bootstrap_hash FROM admin_credentials WHERE id = 1")
        return cursor.fetchone()
    finally:
        conn.close()


def has_password():
    return _row() is not None


def _store(password_hash, bootstrap_hash=None, keep_bootstrap=True):
    if not _ready:
        ensure_table()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if keep_bootstrap:
            cursor.execute(
                "INSERT INTO admin_credentials (id, password_hash) VALUES (1, %s) "
                "ON CONFLICT (id) DO UPDATE SET password_hash = EXCLUDED.password_hash, updated_at = NOW()",
                (password_hash,),
            )
        else:
            cursor.execute(
                "INSERT INTO admin_credentials (id, password_hash, bootstrap_hash) VALUES (1, %s, %s) "
                "ON CONFLICT (id) DO UPDATE SET password_hash = EXCLUDED.password_hash, bootstrap_hash = EXCLUDED.bootstrap_hash, updated_at = NOW()",
                (password_hash, bootstrap_hash),
            )
        conn.commit()
    finally:
        conn.close()


def _verify(stored_hash, password):
    """True when `password` matches the hash. Without a hash a dummy one is checked: the time is the same."""
    global _dummy_hash
    if not stored_hash:
        with _lock:
            if _dummy_hash is None:
                _dummy_hash = HASHER.hash("not-the-password-" + os.urandom(8).hex())
        stored_hash = _dummy_hash
    try:
        return HASHER.verify(stored_hash, password if isinstance(password, str) else "")
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# ----------------------------------------------------------------------------------------------------------------------------- policy
def policy_problem(password, admin_email=""):
    """None when the password may be used, else a code: too_short, too_long, too_common, contains_email."""
    if not isinstance(password, str) or len(password) < MIN_LENGTH:
        return "too_short"
    if len(password) > MAX_LENGTH:
        return "too_long"
    lower = password.casefold()
    for email in admin_emails.parse(admin_email):
        if email in lower or (len(email.split("@")[0]) >= 4 and email.split("@")[0] in lower):
            return "contains_email"
    core = re.sub(r"^[\W\d_]+|[\W\d_]+$", "", lower)
    if lower in COMMON or core in COMMON or len(set(password)) < 6 or any(lower in sequence for sequence in SEQUENCES):
        return "too_common"
    rest = lower
    for word in sorted((word for word in COMMON if len(word) >= 5), key=len, reverse=True):
        rest = rest.replace(word, "")
    if rest != lower and len(rest) < 8:
        return "too_common"                       # common words with a few characters around them
    return None


POLICY_TEXT = {
    "too_short": f"La contraseña debe tener al menos {MIN_LENGTH} caracteres. / The password must have at least {MIN_LENGTH} characters.",
    "too_long": f"La contraseña puede tener como máximo {MAX_LENGTH} caracteres. / The password may have at most {MAX_LENGTH} characters.",
    "too_common": "Esa contraseña es demasiado común o fácil de adivinar. / That password is too common or easy to guess.",
    "contains_email": "La contraseña no puede contener el correo del administrador. / The password may not contain the administrator's e-mail.",
}


# ----------------------------------------------------------------------------------------------------------------------------- bootstrap
def bootstrap(admin_email=""):
    """ADMIN_BOOTSTRAP_PASSWORD -> the password, when its value is new. Idempotent; logs only the event. Returns what happened."""
    value = os.getenv(ENV_BOOTSTRAP, "")
    if not value:
        return "absent"
    if not _ready:
        ensure_table()
    reason = policy_problem(value, admin_email)          # a rule code (too_short...), never the value
    if reason:
        logger.warning("%s was NOT used: it does not meet the password rules (%s)", ENV_BOOTSTRAP, reason)
        return "refused"
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext('admin_credentials_bootstrap'))")      # two servers starting at once: one does it
        cursor.execute("SELECT bootstrap_hash FROM admin_credentials WHERE id = 1")
        found = cursor.fetchone()
        if found and found[0] and _verify(found[0], value):
            conn.commit()
            return "unchanged"
        cursor.execute(
            "INSERT INTO admin_credentials (id, password_hash, bootstrap_hash) VALUES (1, %s, %s) "
            "ON CONFLICT (id) DO UPDATE SET password_hash = EXCLUDED.password_hash, bootstrap_hash = EXCLUDED.bootstrap_hash, updated_at = NOW()",
            (HASHER.hash(value), HASHER.hash(value)),
        )
        conn.commit()
    finally:
        conn.close()
    logger.info("the panel password was set from %s", ENV_BOOTSTRAP)
    _audit("", "admin_password_bootstrap", "ok")
    return "set"


# ----------------------------------------------------------------------------------------------------------------------------- the admin uid
def admin_uid(admin_email):
    """The Firebase uid of ADMIN_EMAIL (Admin SDK), cached 10 minutes (1 minute when it could not be found). None when unknown."""
    email = admin_emails.primary(admin_email)               # the panel password is the main administrator's (the first address)
    if not email:
        return None
    now = time.monotonic()
    with _lock:
        if _uid_cache["email"] == email and _uid_cache["until"] > now:
            return _uid_cache["uid"]
    try:
        user = firebase_accounts.get_user_by_email(email)
        uid = user["uid"] if user and not user.get("disabled") else None
    except Exception as problem:  # noqa: BLE001
        logger.warning("the administrator's uid could not be looked up (%s)", type(problem).__name__)
        uid = None
    with _lock:
        _uid_cache.update(email=email, uid=uid, until=now + (600 if uid else 60))
    return uid


def forget_uid():
    with _lock:
        _uid_cache.update(email=None, uid=None, until=0.0)


def is_entry_token(claims):
    """A login made with the custom token that THIS server gives after the panel password (only the server can sign it, and it only signs it for the
    administrator's uid): the password was the proof, so the e-mail of the account does not have to be verified (it may not even receive mail)."""
    firebase = claims.get("firebase") if isinstance(claims.get("firebase"), dict) else {}
    return str(firebase.get("sign_in_provider") or "") == "custom" and claims.get(CLAIM) == "password"


def custom_login_ok(claims, admin_email):
    """A login made with a custom token is the administrator's ONLY when it carries our claim and its uid is the administrator's. Any other
    kind of login (e-mail, Google) is not judged here (True)."""
    firebase = claims.get("firebase") if isinstance(claims.get("firebase"), dict) else {}
    if str(firebase.get("sign_in_provider") or "") != "custom":
        return True
    uid = str(claims.get("user_id") or claims.get("sub") or "")
    wanted = admin_uid(admin_email)
    return bool(uid) and bool(wanted) and hmac.compare_digest(uid, wanted) and claims.get(CLAIM) == "password"


# ----------------------------------------------------------------------------------------------------------------------------- audit
def _ip_tag(ip):
    """A short, salted hash of the address: enough to tell two addresses apart in the list, never the address."""
    try:
        key = challenge.secret_key()                          # a server secret (never shown): the tag can not be reversed by trying every address
    except Exception:  # noqa: BLE001
        key = b"admin-entry"
    return hmac.new(key, str(ip).encode("utf-8"), hashlib.sha256).hexdigest()[:10]


def _audit(ip_tag, action, outcome):
    from client_lifecycle import audit
    audit({"sub": ""}, action, None, outcome, detail=ip_tag or None)


def recent_accesses(limit=20):
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT at, action, outcome, detail FROM admin_audit_log WHERE action = ANY(%s) ORDER BY id DESC LIMIT %s",
            (list(AUDIT_ACTIONS), limit),
        )
        return [{"at": at.isoformat() + "Z" if at else None, "action": action, "outcome": outcome, "ip": detail or None}
                for at, action, outcome, detail in cursor.fetchall()]
    finally:
        conn.close()


def failures_last_day():
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM admin_audit_log WHERE action = 'admin_entry_login' AND outcome = 'fail' "
            "AND at > (NOW() AT TIME ZONE 'UTC') - INTERVAL '24 hours'"
        )
        return int(cursor.fetchone()[0])
    finally:
        conn.close()


def is_locked():
    return LOCKED.peek("all") > 0


def _too_many(retry_after):
    return JSONResponse(
        {"detail": {"code": "rate_limited", "message": "Demasiados intentos. Espera unos minutos. / Too many attempts. Please wait a few minutes.",
                    "retry_after": retry_after}},
        status_code=429, headers={"Retry-After": str(retry_after), **web_safety.SECURITY_HEADERS},
    )


def _generic_failure(needs_challenge):
    return JSONResponse(
        {"detail": {"code": "invalid_credentials", "message": "Acceso no válido. / Access denied.", "challenge": bool(needs_challenge)}},
        status_code=401, headers=web_safety.SECURITY_HEADERS,
    )


# ----------------------------------------------------------------------------------------------------------------------------- routes
class EntryLogin(In):
    segment: Short = ""
    password: Short = ""
    challenge: Challenge | None = None


class PasswordChange(In):
    current: Short = ""
    new: Short
    repeat: Short


def _attempt(segment, password, ip, admin_email, challenge_payload):
    """The work of one login, in a thread. Returns ("locked" | "limited" | "challenge" | "fail" | "ok" | "unavailable", extra)."""
    key = admin_access._key(ip)
    if is_locked():
        return "locked", None
    failures = IP_FAILS.peek(key)
    if failures >= IP_FAILURES:
        return "limited", None
    if failures >= 1:
        challenge.check_and_use(challenge_payload)            # 400 challenge_failed when it is missing or wrong (not a failure of the password)
    row = _row()
    path_ok = admin_access.matches(segment)                   # constant time; the hash below is checked whatever this says
    password_ok = _verify(row[0] if row else None, password)
    if path_ok and password_ok and row:
        uid = admin_uid(admin_email)
        if not uid:
            logger.warning("admin entry: the password was right but the administrator's account could not be found")
            return "unavailable", None
        try:
            token = firebase_accounts.custom_token(uid, {CLAIM: "password"})
        except Exception as problem:  # noqa: BLE001
            logger.warning("admin entry: no custom token (%s)", type(problem).__name__)
            return "unavailable", None
        try:
            if HASHER.check_needs_rehash(row[0]):
                _store(HASHER.hash(password))
        except Exception:  # noqa: BLE001
            pass
        _audit(_ip_tag(ip), "admin_entry_login", "ok")
        return "ok", token
    IP_FAILS.hit(key)
    total = ALL_FAILS.hit("all")
    _audit(_ip_tag(ip), "admin_entry_login", "fail")
    if total >= GLOBAL_FAILURES and not is_locked():
        LOCKED.hit("all")
        logger.warning("admin entry closed for everybody for %d minutes (too many failures)", LOCK_SECONDS // 60)
        _audit("", "admin_entry_lock", "locked")
    return "fail", None


def register_admin_entry_routes(app, require_admin, admin_email):
    """`admin_email` is a function (main.ADMIN_EMAIL read when called)."""

    @app.on_event("startup")
    def _startup():
        try:
            ensure_table()
            bootstrap(admin_email())
        except Exception as problem:  # noqa: BLE001
            print(f"admin entry could not be prepared: {type(problem).__name__}")

    @app.post("/admin-entry/login")
    async def entry_login(body: EntryLogin, request: Request):
        ip = web_safety.get_client_ip(request)
        outcome, token = await run_in_threadpool(_attempt, body.segment, body.password, ip, admin_email(), body.challenge)
        if outcome == "ok":
            return JSONResponse({"token": token}, headers={"Cache-Control": "no-store", **web_safety.SECURITY_HEADERS})
        if outcome == "locked":
            return _too_many(LOCK_SECONDS)
        if outcome == "limited":
            return _too_many(WINDOW_SECONDS)
        if outcome == "unavailable":
            raise error(503, "unavailable", "El acceso no está disponible ahora. / Access is not available right now.")
        await _sleep(FAIL_DELAY_SECONDS)
        return _generic_failure(needs_challenge=True)

    @app.get("/admin/admin-entry")
    def entry_status(claims=Depends(require_admin)):
        return {
            "path_from_env": admin_access.path_from_env(),
            "has_password": has_password(),
            "locked": is_locked(),
            "min_length": MIN_LENGTH,
            "accesses": recent_accesses(20),
            "failures_24h": failures_last_day(),
        }

    @app.post("/admin/settings/admin-password")
    def change_password(body: PasswordChange, claims=Depends(require_admin), authorization: str | None = Header(default=None)):
        account = str(claims.get("user_id") or claims.get("sub") or "")
        if CHANGE_FAILS.peek(account) >= 5:
            raise HTTPException(status_code=429, detail={"code": "rate_limited", "message": "Demasiados intentos. Espera unos minutos. / Too many attempts. Please wait a few minutes."},
                                headers={"Retry-After": str(WINDOW_SECONDS)})
        row = _row()
        if row and not _verify(row[0], body.current):
            CHANGE_FAILS.hit(account)
            raise error(400, "wrong_current", "La contraseña actual no es correcta. / The current password is not correct.")
        if body.new != body.repeat:
            raise error(400, "mismatch", "Las dos contraseñas nuevas no coinciden. / The two new passwords do not match.")
        problem = policy_problem(body.new, admin_email())
        if problem:
            raise error(400, problem, POLICY_TEXT[problem])
        _store(HASHER.hash(body.new))
        _audit("", "admin_password_change", "ok")
        revoked = False
        uid = str(claims.get("user_id") or claims.get("sub") or "")
        try:
            firebase_accounts.revoke_logins(uid)               # every session of the administrator must sign in again
            revoked = True
        except Exception as problem_:  # noqa: BLE001
            logger.warning("the administrator's sessions could not be revoked (%s)", type(problem_).__name__)
        return {"ok": True, "sessions_revoked": revoked}


async def _sleep(seconds):
    import asyncio
    await asyncio.sleep(seconds)


def reset_limits():
    """Forgets every failure and the lock (tests)."""
    for limit in (IP_FAILS, ALL_FAILS, LOCKED, CHANGE_FAILS):
        limit.clear()
    forget_uid()
