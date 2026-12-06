"""Limpiar cuentas de prueba": deletes the test accounts of clients in one go, safely (docs/SITE_MODE.md, "Limpieza de cuentas de prueba").

Nothing new is deleted here: every account goes through the SAME complete deletion as "Eliminar cliente" (client_lifecycle.perform_delete,
reached through client_erasure.ERASER: Google Calendar events of that client's sessions and trials, database rows, photos, Firebase account,
profile). This module only chooses the accounts, protects the administrator, asks for the safety steps and runs the deletions one by one in
the background with a report.

THE THREE STEPS (the server enforces them, the screen only guides)
  1. GET  /admin/account-cleanup/backup           a zip with the export (readable page + technical JSON) of EVERY client that could be deleted;
     POST /admin/account-cleanup/confirm-backup   "He descargado la copia": only accepted after the zip was made (valid 24 hours).
  2. GET  /admin/account-cleanup/preview          the accounts that would go (name and e-mail shortened, counts, dates) and what stays.
  3. POST /admin/account-cleanup/execute          needs the confirmed copy and the word BORRAR; deletes in the background;
     GET  /admin/account-cleanup/status           progress and final report (deleted, failed and the step where each failure stopped).

THE ADMINISTRATOR IS NEVER A CANDIDATE: every address of ADMIN_EMAIL + ADMIN_EMAILS and the Firebase uid of the main administrator are
excluded when the list is made AND again right before each deletion. If ADMIN_EMAIL is not set or the uid does not resolve, the tool refuses
to list, back up or run (409 admin_not_configured / admin_unresolved): without knowing who the administrator is, nothing is deleted.

STAYS: the administrator, treinadores, the pack catalogue, schedules, settings, the landing, admin_audit_log and the contact messages that do
not carry the e-mail of a deleted account. As in the complete deletion, the packs SOLD to a deleted client stay anonymized (accounting).
No e-mail is sent to anybody; the calendar events are removed silently. Logs and the audit log hold only the action, counts and the
administrator's uid shortened to 6 characters.
"""
import io
import json
import logging
import threading
import zipfile
from datetime import date, datetime, timedelta, timezone

from fastapi import Depends, HTTPException
from fastapi.responses import Response

import admin_emails
import admin_entry
import client_erasure
import client_lifecycle
import export_html
import privacy
from api_models import In
from database import get_connection
from safe_log import safe_error

logger = logging.getLogger("thundbalance.account_cleanup")

WORD = "BORRAR"
BACKUP_VALID_HOURS = 24
MAX_ACCOUNTS = 1000

_lock = threading.Lock()
_working = set()                         # run ids with a worker alive in this process


def _launch(target):
    """Starts the background work (replaced by a direct call in the tests)."""
    threading.Thread(target=target, name="account-cleanup", daemon=True).start()


LAUNCH = _launch


# ----------------------------------------------------------------------------------------------------------------------------- schema
def ensure_tables():
    """Idempotent, run at startup."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("CREATE TABLE IF NOT EXISTS account_cleanup_state (key TEXT PRIMARY KEY, value TEXT, updated_at TIMESTAMP NOT NULL DEFAULT NOW())")
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS account_cleanup_runs (
                id SERIAL PRIMARY KEY,
                started_at TIMESTAMP NOT NULL DEFAULT NOW(),
                finished_at TIMESTAMP,
                status TEXT NOT NULL DEFAULT 'running',
                total INTEGER NOT NULL DEFAULT 0,
                done INTEGER NOT NULL DEFAULT 0,
                failed INTEGER NOT NULL DEFAULT 0,
                admin_uid TEXT)
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS account_cleanup_items (
                run_id INTEGER NOT NULL,
                client_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                reason TEXT,
                PRIMARY KEY (run_id, client_id))
            """
        )
        conn.commit()
    finally:
        cursor.close()
        conn.close()


def _state_get(cursor, key):
    cursor.execute("SELECT value FROM account_cleanup_state WHERE key = %s", (key,))
    row = cursor.fetchone()
    return row[0] if row else None


def _state_set(cursor, key, value):
    cursor.execute(
        "INSERT INTO account_cleanup_state (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()",
        (key, value),
    )


def _fresh(value):
    """Is this ISO moment (UTC) less than BACKUP_VALID_HOURS old?"""
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - moment < timedelta(hours=BACKUP_VALID_HOURS)


def _now():
    return datetime.now(timezone.utc).isoformat()


# ----------------------------------------------------------------------------------------------------------- the administrator
def _refuse(code, message):
    return HTTPException(status_code=409, detail={"code": code, "message": message})


def admin_context(admin_email_fn):
    """(addresses, uid) of the administrator, or a 409 when either is unknown: then nothing may be deleted."""
    group = admin_email_fn()
    addresses = admin_emails.parse(group)
    if not addresses:
        raise _refuse("admin_not_configured", "ADMIN_EMAIL no está definido: no se puede limpiar. / ADMIN_EMAIL is not set: the clean-up is refused.")
    uid = admin_entry.admin_uid(group)
    if not uid:
        raise _refuse("admin_unresolved", "No se ha podido identificar la cuenta del administrador: no se puede limpiar. / The administrator's account could not be identified: the clean-up is refused.")
    return addresses, uid


def _short(claims):
    return str((claims or {}).get("sub") or (claims or {}).get("user_id") or "")[:6]


def _candidates(cursor, addresses, admin_uid, claims):
    """Every client that could be deleted: all of them but the administrator (any of their addresses, or their Firebase uid) and the caller."""
    caller_email = str((claims or {}).get("email") or "").strip().casefold()
    protected = list(addresses) + ([caller_email] if caller_email else [])
    cursor.execute(
        """
        SELECT id, nome, email, firebase_uid FROM users
        WHERE LOWER(TRIM(COALESCE(email, ''))) <> ALL(%s)
          AND (firebase_uid IS NULL OR firebase_uid <> %s)
        ORDER BY id LIMIT %s
        """,
        (protected, admin_uid, MAX_ACCOUNTS),
    )
    return cursor.fetchall()


def _is_protected(cursor, client_id, addresses, admin_uid, claims):
    """The check made again right before each deletion (the list may be old, the call may be direct)."""
    cursor.execute("SELECT email, firebase_uid FROM users WHERE id = %s", (client_id,))
    row = cursor.fetchone()
    if not row:
        return False
    email = str(row[0] or "").strip().casefold()
    caller_email = str((claims or {}).get("email") or "").strip().casefold()
    return email in addresses or (bool(caller_email) and email == caller_email) or (bool(row[1]) and row[1] == admin_uid)


# --------------------------------------------------------------------------------------------------------------------- shortening
def short_name(name):
    parts = str(name or "").split()
    if not parts:
        return "—"
    return parts[0][:20] + (f" {parts[-1][0]}." if len(parts) > 1 else "")


def short_email(email):
    local, _, domain = str(email or "").partition("@")
    if not domain:
        return "—"
    return f"{local[:1]}***@{domain}"


# ------------------------------------------------------------------------------------------------------------------------ the data
def _dates(cursor, client_id):
    cursor.execute("SELECT MIN(session_date), MAX(session_date) FROM sessions WHERE user_id = %s", (client_id,))
    low, high = cursor.fetchone()
    return (low.isoformat() if low else None), (high.isoformat() if high else None)


def build_preview(cursor, addresses, admin_uid, claims):
    rows = _candidates(cursor, addresses, admin_uid, claims)
    accounts = []
    for client_id, name, email, _uid in rows:
        counts = client_erasure.preview(cursor, client_id) or {}
        first, last = _dates(cursor, client_id)
        accounts.append({
            "id": client_id,
            "name": short_name(name),
            "email": short_email(email),
            "packs": counts.get("packs_anonymized", 0),
            "sessions": counts.get("sessions", 0),
            "calendar_events": counts.get("calendar_events", 0),
            "first_date": first,
            "last_date": last,
        })
    emails = [str(row[2] or "").strip().casefold() for row in rows]
    cursor.execute("SELECT COUNT(*) FROM contact_messages")
    all_messages = int(cursor.fetchone()[0] or 0)
    cursor.execute("SELECT COUNT(*) FROM contact_messages WHERE LOWER(TRIM(COALESCE(email, ''))) = ANY(%s)", (emails,))
    linked = int(cursor.fetchone()[0] or 0)
    cursor.execute("SELECT COUNT(*) FROM users")
    users_total = int(cursor.fetchone()[0] or 0)
    return {
        "accounts": accounts,
        "kept": {
            "administrators": max(users_total - len(rows), 0),
            "contact_messages": all_messages - linked,           # messages whose address is not the one of a deletable account
            "contact_messages_deleted_with_accounts": linked,
        },
    }


def build_backup(cursor, addresses, admin_uid, claims):
    """A zip with, for every deletable client, the readable page and the technical JSON (file names carry the number only)."""
    buffer = io.BytesIO()
    count = 0
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for client_id, *_ in _candidates(cursor, addresses, admin_uid, claims):
            data = privacy.build_export(cursor, client_id)
            if data is None:
                continue
            language = (data.get("profile") or {}).get("language")
            archive.writestr(f"cliente-{client_id}/datos.html", export_html.render_html(data, language))
            archive.writestr(f"cliente-{client_id}/datos.json", json.dumps(data, ensure_ascii=False, indent=2, default=str))
            count += 1
    return buffer.getvalue(), count


# ---------------------------------------------------------------------------------------------------------------------------- runs
def _unfinished_run(cursor):
    cursor.execute(
        """
        SELECT r.id FROM account_cleanup_runs r
        WHERE r.status IN ('running', 'partial') AND EXISTS
              (SELECT 1 FROM account_cleanup_items i WHERE i.run_id = r.id AND i.status IN ('pending', 'failed'))
        ORDER BY r.id DESC LIMIT 1
        """
    )
    row = cursor.fetchone()
    return row[0] if row else None


def read_status(cursor):
    cursor.execute("SELECT id, status, total, done, failed, started_at, finished_at FROM account_cleanup_runs ORDER BY id DESC LIMIT 1")
    run = cursor.fetchone()
    cursor.execute("SELECT value FROM account_cleanup_state WHERE key = 'backup_confirmed_at'")
    confirmed = cursor.fetchone()
    cursor.execute("SELECT value FROM account_cleanup_state WHERE key = 'backup_at'")
    made = cursor.fetchone()
    result = {"backup_made": bool(made and _fresh(made[0])), "backup_confirmed": bool(confirmed and _fresh(confirmed[0])), "run": None}
    if run:
        cursor.execute("SELECT client_id, status, reason FROM account_cleanup_items WHERE run_id = %s ORDER BY client_id", (run[0],))
        items = cursor.fetchall()
        result["run"] = {
            "id": run[0], "status": run[1], "total": run[2], "done": run[3], "failed": run[4],
            "started_at": run[5].isoformat() if run[5] else None, "finished_at": run[6].isoformat() if run[6] else None,
            "pending": sum(1 for item in items if item[1] == "pending"),
            "resumable": run[1] in ("running", "partial") and any(item[1] in ("pending", "failed") for item in items),
            "failures": [{"id": item[0], "reason": item[2] or "error"} for item in items if item[1] == "failed"],
        }
    return result


def _reason(error):
    """Why a deletion did not finish: the step where it stopped, or a short code. Never anything personal."""
    if isinstance(error, HTTPException):
        detail = error.detail if isinstance(error.detail, dict) else {}
        if detail.get("code") == "delete_incomplete":
            remaining = detail.get("remaining") or []
            return str(remaining[0] if remaining else "incomplete")[:20]
        if detail.get("code") == "protected_account":
            return "protected"
        return f"http_{error.status_code}"
    return "error"


def work(run_id, claims, admin_email_fn):
    """Deletes the pending accounts of a run, one by one. Safe to run again (a deleted account counts as done; 'not found' is success)."""
    with _lock:
        if run_id in _working:
            return
        _working.add(run_id)
    audit_claims = {"sub": _short(claims)}
    try:
        try:
            addresses, uid = admin_context(admin_email_fn)
        except HTTPException as refusal:
            _finish(run_id, "failed", audit_claims, note=refusal.detail.get("code"))
            return
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("UPDATE account_cleanup_items SET status = 'pending', reason = NULL WHERE run_id = %s AND status = 'failed'", (run_id,))
            conn.commit()
            cursor.execute("SELECT client_id FROM account_cleanup_items WHERE run_id = %s AND status = 'pending' ORDER BY client_id", (run_id,))
            pending = [row[0] for row in cursor.fetchall()]
            for client_id in pending:
                outcome, reason = "done", None
                try:
                    if _is_protected(cursor, client_id, addresses, uid, claims):
                        outcome, reason = "failed", "protected"
                    elif client_erasure.ERASER is None:
                        outcome, reason = "failed", "unavailable"
                    else:
                        client_erasure.ERASER(client_id, {"sub": _short(claims), "email": (claims or {}).get("email", "")})
                except HTTPException as error:
                    if error.status_code != 404:                      # 404: the profile is already gone, which is what we wanted
                        outcome, reason = "failed", _reason(error)
                except Exception as error:  # noqa: BLE001
                    logger.error("account cleanup: one account failed (%s)", safe_error(error))
                    outcome, reason = "failed", "error"
                conn.rollback()
                cursor.execute("UPDATE account_cleanup_items SET status = %s, reason = %s WHERE run_id = %s AND client_id = %s", (outcome, reason, run_id, client_id))
                cursor.execute(
                    "UPDATE account_cleanup_runs SET done = (SELECT COUNT(*) FROM account_cleanup_items WHERE run_id = %s AND status = 'done'),"
                    " failed = (SELECT COUNT(*) FROM account_cleanup_items WHERE run_id = %s AND status = 'failed') WHERE id = %s",
                    (run_id, run_id, run_id),
                )
                conn.commit()
        finally:
            cursor.close()
            conn.close()
        _finish(run_id, None, audit_claims)
    except Exception as error:  # noqa: BLE001
        logger.error("account cleanup stopped (%s)", safe_error(error))
        _finish(run_id, "partial", audit_claims)
    finally:
        with _lock:
            _working.discard(run_id)


def _finish(run_id, forced, audit_claims, note=None):
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT COUNT(*) FILTER (WHERE status = 'done'), COUNT(*) FILTER (WHERE status = 'failed'), COUNT(*) FROM account_cleanup_items WHERE run_id = %s", (run_id,))
        done, failed, total = cursor.fetchone()
        status = forced or ("done" if failed == 0 and done == total else "partial")
        cursor.execute(
            "UPDATE account_cleanup_runs SET status = %s, done = %s, failed = %s, finished_at = NOW() WHERE id = %s",
            (status, done, failed, run_id),
        )
        conn.commit()
    finally:
        cursor.close()
        conn.close()
    client_lifecycle.audit(audit_claims, "account_cleanup_end", None, "ok" if status == "done" else "partial", f"done={done} failed={failed} total={total}" + (f" {note}" if note else ""))


# -------------------------------------------------------------------------------------------------------------------------- routes
class ConfirmBackup(In):
    confirm: bool = False


class ExecutePayload(In):
    ids: list[int] = []
    confirm_word: str = ""
    confirm_backup: bool = False


def register_account_cleanup_routes(app, require_admin, admin_email_fn):
    """`admin_email_fn()` returns the administrators' addresses as a comma separated text (main._admin_group)."""

    def with_cursor(work_fn):
        conn = get_connection()
        cursor = conn.cursor()
        try:
            result = work_fn(cursor)
            conn.commit()
            return result
        except HTTPException:
            conn.rollback()
            raise
        except Exception as error:  # noqa: BLE001
            conn.rollback()
            logger.error("account cleanup request failed (%s)", safe_error(error))
            raise HTTPException(status_code=500, detail="Could not complete the request") from error
        finally:
            cursor.close()
            conn.close()

    @app.on_event("startup")
    def _startup():
        try:
            ensure_tables()
        except Exception as error:  # noqa: BLE001
            print(f"account cleanup tables could not be prepared: {type(error).__name__}")

    @app.get("/admin/account-cleanup/status")
    def cleanup_status(claims=Depends(require_admin)):
        ensure_tables()
        return with_cursor(read_status)

    @app.get("/admin/account-cleanup/preview")
    def cleanup_preview(claims=Depends(require_admin)):
        ensure_tables()
        addresses, uid = admin_context(admin_email_fn)
        return with_cursor(lambda cursor: build_preview(cursor, addresses, uid, claims))

    @app.get("/admin/account-cleanup/backup")
    def cleanup_backup(claims=Depends(require_admin)):
        ensure_tables()
        addresses, uid = admin_context(admin_email_fn)

        def make(cursor):
            data, count = build_backup(cursor, addresses, uid, claims)
            _state_set(cursor, "backup_at", _now())
            _state_set(cursor, "backup_confirmed_at", "")          # a new copy must be confirmed again
            return data, count
        data, count = with_cursor(make)
        client_lifecycle.audit({"sub": _short(claims)}, "account_cleanup_backup", None, "ok", f"accounts={count}")
        headers = {
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="thundbalance-copia-clientes-{date.today().isoformat()}.zip"',
        }
        return Response(content=data, media_type="application/zip", headers=headers)

    @app.post("/admin/account-cleanup/confirm-backup")
    def cleanup_confirm_backup(body: ConfirmBackup, claims=Depends(require_admin)):
        ensure_tables()
        if not body.confirm:
            raise HTTPException(status_code=422, detail={"code": "confirmation_required", "message": "Confirma que has descargado la copia. / Confirm that you downloaded the copy."})

        def confirm(cursor):
            if not _fresh(_state_get(cursor, "backup_at")):
                raise _refuse("backup_missing", "Primero hay que generar y descargar la copia. / The copy must be generated and downloaded first.")
            _state_set(cursor, "backup_confirmed_at", _now())
            return read_status(cursor)
        return with_cursor(confirm)

    @app.post("/admin/account-cleanup/execute")
    def cleanup_execute(body: ExecutePayload, claims=Depends(require_admin)):
        ensure_tables()
        addresses, uid = admin_context(admin_email_fn)                       # without a known administrator nothing runs
        if body.confirm_word != WORD:
            raise HTTPException(status_code=422, detail={"code": "confirmation_required", "message": f"Escribe {WORD} para confirmar. / Type {WORD} to confirm."})
        if len(body.ids) > MAX_ACCOUNTS:
            raise HTTPException(status_code=422, detail={"code": "too_many", "message": "Demasiadas cuentas. / Too many accounts."})

        def start(cursor):
            if not body.confirm_backup or not _fresh(_state_get(cursor, "backup_confirmed_at")):
                raise _refuse("backup_required", "Hay que descargar y confirmar la copia de seguridad antes de borrar. / Download and confirm the backup before deleting.")
            run_id = _unfinished_run(cursor)                                 # a run that stopped half way continues (same accounts)
            excluded = 0
            if run_id is None:
                allowed = {row[0] for row in _candidates(cursor, addresses, uid, claims)}
                wanted = sorted(set(body.ids))
                chosen = [item for item in wanted if item in allowed]
                excluded = sum(1 for item in wanted if item not in allowed and _exists(cursor, item))   # the administrator, or somebody who was never listed
                if not chosen:
                    return {"run": None, "total": 0, "excluded": excluded, "message": "nothing_to_delete"}
                cursor.execute("INSERT INTO account_cleanup_runs (total, admin_uid) VALUES (%s, %s) RETURNING id", (len(chosen), _short(claims)))
                run_id = cursor.fetchone()[0]
                for item in chosen:
                    cursor.execute("INSERT INTO account_cleanup_items (run_id, client_id) VALUES (%s, %s)", (run_id, item))
                client_lifecycle.audit({"sub": _short(claims)}, "account_cleanup_start", None, "ok", f"accounts={len(chosen)} excluded={excluded}")
            else:
                cursor.execute("UPDATE account_cleanup_runs SET status = 'running', finished_at = NULL WHERE id = %s", (run_id,))
            return {"run": run_id, "excluded": excluded}
        answer = with_cursor(start)
        if answer.get("run"):
            run_id = answer["run"]
            LAUNCH(lambda: work(run_id, claims, admin_email_fn))
        return answer


def _exists(cursor, client_id):
    cursor.execute("SELECT 1 FROM users WHERE id = %s", (client_id,))
    return cursor.fetchone() is not None
