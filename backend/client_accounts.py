"""Clients created by the admin: login account + profile (+ optional pack),
welcome email, resend of credentials, and the "password changed" flag.

Rules kept here:
- every /admin route needs the administrator (require_admin: Firebase ID token
  verified on the server, email must equal ADMIN_EMAIL);
- the password is generated here, set in Firebase only, emailed once, and never
  stored in Postgres, logged, or returned by any endpoint;
- if anything fails after something was created, it is undone (database rows,
  Google Calendar events, the Firebase account).
"""
import logging
from safe_log import log_error, safe_error

import psycopg2.errors
from fastapi import Depends, HTTPException
from pydantic import BaseModel

import calendar_feed
import client_lang
import inbox
import pricing
import firebase_accounts as accounts
import tax_id
import validators
from database import get_connection
from emails import send_email_async
from emails.dates import parse_madrid
from emails.pack_emails import ICS_CONTENT_TYPE, ICS_FILENAME
from emails.transport import validate_address
from emails.welcome_emails import build_staff_client_created, build_welcome_email
import pack_schedule
from packs import create_pack, publish_calendar
from trial_notifications import studio_address
from pydantic import Field
from api_models import In, Name, Email, Short, Code, Day, Id
from typing import Annotated

logger = logging.getLogger("thundbalance.accounts")

SEND_TIMEOUT = 40


class ClientPack(In):
    pack_id: Id                        # a pack of the catalogue
    sessions_per_week: Annotated[int, Field(ge=1, le=7)]
    schedule: Annotated[list[pack_schedule.ScheduleEntry], Field(max_length=7)]      # one entry per training day: weekday, hour and trainer
    start_date: Day
    allow_conflicts: bool = False
    # individual (default) | dual; a dual pack needs the second person (the price is worked out by the server)
    session_type: Code | None = None
    second_person_name: Name | None = None
    second_person_email: Email | None = None
    share_calendar: bool = True      # the client sees the events in THEIR Google Calendar (a guest of each event)


class CreateClient(In):
    name: Name
    email: Email
    phone: Code | None = None
    country_code: Code | None = None
    city: Short | None = None
    address: Short | None = None
    postal_code: Code | None = None
    # invoicing (optional): document type DNI | NIE | PASSPORT | OTHER, document, country
    tax_id_type: Code | None = None
    tax_id: Code | None = None
    country: Code | None = None
    lang: Code | None = None      # language of the client (en | es | ca): their e-mails go out in it; the panel offers Spanish by default
    pack: ClientPack | None = None


def ensure_account_fields():
    """Idempotent migration, run at startup (also on the production database)."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE")
        # Invoicing data. morada / cidade / cep already existed and are the billing
        # address; only the document and the country are new. Old rows stay NULL.
        cursor.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS tax_id_type TEXT")
        cursor.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS tax_id TEXT")
        cursor.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS country TEXT")
        # the language the client has on the site (en | es | ca): the language of every e-mail to them (client_lang.py)
        cursor.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS lang TEXT")
        conn.commit()
    finally:
        cursor.close()
        conn.close()


def _bilingual(es, en):
    return f"{es} / {en}"


CLIENT_EXISTS = _bilingual(
    "Este email ya es un cliente. Abre su ficha y crea el pack desde ahí.",
    "This email is already a client. Open their profile and create the pack from there.",
)
LOGIN_EXISTS = _bilingual(
    "Este email ya tiene una cuenta de acceso, pero no figura como cliente. No se ha creado nada. Revisa el email o contacta con soporte.",
    "This email already has a login account but is not listed as a client. Nothing was created. Check the email or contact support.",
)
UNAVAILABLE = _bilingual(
    "La creación de cuentas no está configurada en el servidor.",
    "Account creation is not configured on the server.",
)


def _unavailable(reason):
    """503 text with the reason Firebase Admin is not ready (never a secret)."""
    return f"{UNAVAILABLE} [{reason}]"
FAILED = _bilingual(
    "No se pudo completar la operación. No se ha creado nada.",
    "The operation could not be completed. Nothing was created.",
)


def _text(value, limit):
    return " ".join(str(value or "").split())[:limit] or None


def _pack_summary(cursor, user_id):
    """The client's active pack as an email summary (None without one)."""
    cursor.execute(
        """
        SELECT p.nome, up.sessions_per_week, up.preferred_days, up.start_date, up.end_date, t.nome,
               up.session_type, up.second_person_name, up.price_per_session, up.total_price
        FROM user_plans up
        JOIN plans p ON p.id = up.plan_id
        LEFT JOIN trainers t ON t.id = up.trainer_id
        WHERE up.user_id = %s AND up.active
        ORDER BY up.id DESC LIMIT 1
        """,
        (user_id,),
    )
    plan = cursor.fetchone()
    if not plan:
        return None
    plan_name, per_week, days, start, end, trainer, session_type, second_name, price, total_price = plan
    cursor.execute(
        """
        SELECT s.id, s.session_date, s.session_time, s.session_number, t.nome
        FROM sessions s LEFT JOIN trainers t ON t.id = s.trainer_id
        WHERE s.user_id = %s AND s.status = 'Booked'
          AND (%s::date IS NULL OR s.session_date >= %s::date)
          AND (%s::date IS NULL OR s.session_date <= %s::date)
        ORDER BY s.session_date, s.session_time
        """,
        (user_id, start, start, end, end),
    )
    sessions = [
        {"id": row[0], "start": parse_madrid(str(row[1]), str(row[2])[:5]), "number": row[3], "trainer": row[4] or trainer}
        for row in cursor.fetchall()
    ]
    if not sessions:
        return None
    return {
        "plan_name": plan_name, "sessions_per_week": per_week,
        "days": [day.strip() for day in str(days or "").split(",") if day.strip()],
        "trainer": trainer, "sessions": sessions, "session_type": session_type, "second_person_name": second_name,
        "price_per_session": price, "total_price": total_price,
    }


def send_welcome(name, email, password, pack_summary):
    """Sends the welcome email (with pack summary and .ics when there is a
    pack) and, separately, a password-free notice to the studio. The client's email is in the client's language
    (client_lang.resolve_client_lang: the one chosen when the profile was created, else English); the studio's copy in
    Spanish. Waits for the client's email so the panel can tell the admin what happened. Returns
    {"sent": bool, "problem": str}. Never raises, never logs the password."""
    try:
        if pack_summary:
            pack_summary["calendar_links"] = calendar_feed.links_for_email(email)
        lang = client_lang.resolve_client_lang(email=email)
        subject, html, text, ics = build_welcome_email(name, email, password, pack_summary, lang)
        attachments = [{"filename": ICS_FILENAME, "content_type": ICS_CONTENT_TYPE, "data": ics.encode("utf-8")}] if ics else None
        future = send_email_async(email, subject, html, text, attachments=attachments, kind="welcome", lang=lang)

        team_subject, team_html, team_text = build_staff_client_created(name, email, pack_summary)
        send_email_async(studio_address(), team_subject, team_html, team_text, kind="welcome_team", lang="es")

        result = future.result(timeout=SEND_TIMEOUT)
        return {"sent": bool(result.ok), "problem": "" if result.ok else result.error}
    except Exception as error:  # noqa: BLE001
        logger.error("Welcome email failed (%s)", type(error).__name__)
        return {"sent": False, "problem": "error"}


def register_client_account_routes(app, require_admin, require_client):

    @app.get("/admin/firebase-status", dependencies=[Depends(require_admin)])
    def firebase_status():
        """Is Firebase Admin ready? {"firebase_admin_ready": bool, "reason": text}.
        The reason is "ok" or one of: variável em falta, ficheiro não encontrado,
        JSON inválido, pacote em falta, inicialização falhou. Nothing else."""
        ready, reason = accounts.status()
        return {"firebase_admin_ready": ready, "reason": reason}

    @app.post("/admin/clients", dependencies=[Depends(require_admin)])
    def admin_create_client(data: CreateClient):
        """Creates a client end to end: profile, Firebase login with a generated
        password (must change it at first login), optional pack, welcome email."""
        # Same rules as every other form (validators.py); the phone is stored as E.164.
        try:
            name = validators.validate_name(data.name, "name", 120)
            email = validators.validate_email(data.email)
            phone = validators.validate_phone(data.phone, data.country_code) if _text(data.phone, 40) else None
            country_code = validators.split_phone(phone)[0] if phone else _text(data.country_code, 10)
            postal = None
            if _text(data.postal_code, 20):
                region = validators.region_of_phone(phone) or data.country or "ES"
                postal = validators.validate_postal_code(data.postal_code, region)
            doc_type, document = validators.validate_tax_id(data.tax_id_type, data.tax_id)
        except validators.FieldError as error:
            raise validators.http_error(error) from None

        conn = get_connection()
        cursor = conn.cursor()
        uid = None
        pack_summary = None
        pack_info = None
        try:
            # Every refusal that can be known up front comes BEFORE anything is written (and long before any Google call).
            cursor.execute("SELECT id FROM users WHERE LOWER(email) = %s", (email,))
            existing = cursor.fetchone()
            if existing:
                raise HTTPException(status_code=409, detail={"code": "client_exists", "existing_client_id": existing[0], "message": CLIENT_EXISTS})
            try:
                has_login = accounts.get_user_by_email(email) is not None
            except (accounts.AccountsUnavailable, accounts.AccountError):
                has_login = False                  # not known: creating the login below reports it, still before any Google call
            if has_login:
                raise HTTPException(status_code=409, detail={"code": "login_exists", "message": LOGIN_EXISTS})

            cursor.execute(
                """
                INSERT INTO users (nome, email, telefone, codigo_pais, cidade, morada, cep, must_change_password,
                                   tax_id_type, tax_id, country, lang)
                VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE, %s, %s, %s, %s)
                RETURNING id
                """,
                (name, email, phone, country_code, _text(data.city, 80),
                 _text(data.address, 200), postal, doc_type, document, _text(data.country, 60), client_lang.valid_lang(data.lang)),
            )
            user_id = cursor.fetchone()[0]

            if data.pack:
                pack = data.pack
                created = create_pack(
                    cursor,
                    user_id=user_id, client_name=name, client_email=email,
                    catalog_pack_id=pack.pack_id,
                    sessions_per_week=pack.sessions_per_week, schedule=pack.schedule, start_date=pack.start_date,
                    allow_conflicts=pack.allow_conflicts, session_type=pack.session_type,
                    second_person_name=pack.second_person_name, second_person_email=pack.second_person_email,
                    calendar_share=pack.share_calendar,
                )
                pack_summary = {
                    "client_name": name, "client_email": email, "plan_name": created["plan_name"],
                    "sessions_per_week": pack.sessions_per_week, "days": pack_schedule.weekdays(created["schedule"]),
                    "trainer": created["trainer_label"], "sessions": created["sessions"],
                    "session_type": created["session_type"], "second_person_name": created["second_person_name"],
                    "price_per_session": created["price_per_session"], "total_price": created["total_price"],
                }
                pack_info = {
                    "total_sessions": created["total_sessions"],
                    "calendar_failed": created["calendar_failed"],
                    "calendar_errors": created["calendar_errors"],
                    "calendar_guests_warning": created.get("calendar_guests_warning"),
                    "start_date": created["session_dates"][0],
                    "end_date": created["session_dates"][-1],
                    "session_type": created["session_type"], "price_per_session": pricing.number(created["price_per_session"]),
                    "total_price": pricing.number(created["total_price"]),
                }

            # The login account is created last: if it fails nothing exists outside this (uncommitted) transaction, and no
            # calendar event exists yet: the events are made after the commit, below.
            password = accounts.generate_password()
            uid = accounts.create_login(email, password, name)
            cursor.execute("UPDATE users SET firebase_uid = %s WHERE id = %s", (uid, user_id))
            conn.commit()
        except HTTPException:
            conn.rollback()
            if uid:
                accounts.delete_login(uid)
            raise
        except accounts.EmailAlreadyRegistered:           # somebody registered it a moment ago
            conn.rollback()
            raise HTTPException(status_code=409, detail={"code": "login_exists", "message": LOGIN_EXISTS}) from None
        except accounts.AccountsUnavailable as error:
            conn.rollback()
            log_error(error, op="create_client", logger=logger)
            raise HTTPException(status_code=503, detail=_unavailable(str(error))) from None
        except psycopg2.errors.UniqueViolation:
            # Two requests for the same email at once (double click): the second one loses.
            conn.rollback()
            if uid:
                accounts.delete_login(uid)
            raise HTTPException(status_code=409, detail={"code": "client_exists", "message": CLIENT_EXISTS}) from None
        except Exception as error:  # noqa: BLE001
            conn.rollback()
            if uid:
                accounts.delete_login(uid)
            logger.error("Client creation failed (%s)", type(error).__name__)
            log_error(error)
            raise HTTPException(status_code=500, detail=FAILED) from None
        finally:
            cursor.close()
            conn.close()

        if pack_info:
            # Saved: only now the Google events (and their invitations) are made. Never raises, never deletes.
            publish_calendar(created)
            pack_info["calendar_failed"] = created["calendar_failed"]
            pack_info["calendar_errors"] = created["calendar_errors"]
            pack_info["calendar_guests_warning"] = created.get("calendar_guests_warning")
            inbox.on_pack_created(user_id, created["pack_id"], created["plan_name"])      # the inbox message of the pack (never raises)
        email_result = send_welcome(name, email, password, pack_summary)
        del password
        return {"id": user_id, "email": email_result, "pack": pack_info}

    @app.post("/admin/clients/{client_id}/resend-credentials", dependencies=[Depends(require_admin)])
    def admin_resend_credentials(client_id: int):
        """New temporary password + the welcome email again. Only while the
        client still has the temporary password (has not changed it yet)."""
        conn = get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT nome, email, firebase_uid, must_change_password FROM users WHERE id = %s",
                (client_id,),
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Client not found")
            name, email, uid, must_change = row
            if not must_change or not uid:
                raise HTTPException(
                    status_code=409,
                    detail=_bilingual(
                        "Este cliente ya cambió su contraseña, no se pueden reenviar credenciales.",
                        "This client has already changed their password, credentials cannot be resent.",
                    ),
                )
            pack_summary = _pack_summary(cursor, client_id)

            password = accounts.generate_password()
            try:
                accounts.set_password(uid, password)
            except accounts.AccountsUnavailable as error:
                log_error(error, op="resend_credentials", logger=logger)
                raise HTTPException(status_code=503, detail=_unavailable(str(error))) from None
            except accounts.AccountError:
                raise HTTPException(
                    status_code=502,
                    detail=_bilingual("No se pudo cambiar la contraseña en Firebase.", "The password could not be changed in Firebase."),
                ) from None
        finally:
            cursor.close()
            conn.close()

        email_result = send_welcome(name, email, password, pack_summary)
        del password
        return {"id": client_id, "email": email_result}

    @app.post("/me/password-changed")
    def password_changed(claims=Depends(require_client)):
        """The signed-in client has just changed their password in Firebase:
        the temporary-password notice goes away. (The flag only controls that
        notice; it is not an access control.)"""
        email = str(claims.get("email", "")).strip().lower()
        conn = get_connection()
        cursor = conn.cursor()
        try:
            # the e-mail only identifies the record when it is verified (an unverified address could be anybody's)
            verified = claims.get("email_verified") is True or (claims.get("firebase") or {}).get("sign_in_provider") == "google.com"
            cursor.execute(
                "UPDATE users SET must_change_password = FALSE WHERE firebase_uid = %s OR (%s AND LOWER(email) = %s)",
                (claims.get("sub"), verified, email),
            )
            conn.commit()
            return {"ok": True}
        finally:
            cursor.close()
            conn.close()
