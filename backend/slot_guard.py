"""One trainer, one booking per day and hour: the guard against double bookings that two requests at the same moment could create.

Every check of "is the trainer free?" (availability.slot_problem) and the write that follows used to be two separate steps: two requests at
the same instant could both see the hour free and both book it. Three things close that gap:

1. A database rule: a unique index on sessions (trainer, date, hour) for the booked sessions. A second booking of the same trainer at the
   same hour is refused by PostgreSQL itself, whatever path tries it, and the whole transaction is undone (no Google event is created
   before the commit, so nothing is left behind).
2. The ONLY exception is the one the admin chooses: "Crear igualmente" (allow_conflicts) on a busy trainer marks those sessions
   double_booked = TRUE, and the rule does not count them. Nothing else ever sets it.
3. A lock per trainer and day (pg_advisory_xact_lock) taken before checking and writing: trial sessions live in another table, so the
   index alone can not see a trial and a session at the same hour; with the lock, the paths that book a trainer take turns.

A refused booking answers 409 {"code": "slot_taken", "message": ...} in the language asked (ES / EN / CA).
Double bookings that already existed are never deleted: when the index is created, every booking after the first of a slot is marked
double_booked, and the admin sees them listed (duplicates()) to decide.
"""
import logging

import psycopg2
from fastapi import HTTPException

logger = logging.getLogger("thundbalance.slots")

INDEX = "sessions_one_per_trainer_slot"
LOCK_SPACE = 74611                                   # the first key of the advisory locks of this module (any fixed number)
MESSAGES = {
    "es": "Ese horario ya está ocupado para este entrenador. Elige otro día u hora.",
    "en": "That time is already taken for this trainer. Choose another day or time.",
    "ca": "Aquest horari ja està ocupat per a aquest entrenador. Tria un altre dia o hora.",
}


def ensure_schema(cursor):
    """Idempotent. Adds the flag, marks the double bookings that already exist (never deletes them) and creates the unique rule.
    Run in ONE transaction: CREATE INDEX blocks writes to the table meanwhile, so no new duplicate can appear in between."""
    cursor.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS double_booked BOOLEAN NOT NULL DEFAULT FALSE")
    cursor.execute("SELECT 1 FROM pg_indexes WHERE indexname = %s", (INDEX,))
    if cursor.fetchone():
        return 0
    cursor.execute("LOCK TABLE sessions IN SHARE ROW EXCLUSIVE MODE")
    cursor.execute(
        """
        UPDATE sessions s SET double_booked = TRUE
        FROM (
            SELECT id, ROW_NUMBER() OVER (PARTITION BY trainer_id, session_date, session_time ORDER BY id) AS position
            FROM sessions WHERE status = 'Booked' AND NOT double_booked AND trainer_id IS NOT NULL
        ) ranked
        WHERE s.id = ranked.id AND ranked.position > 1
        """
    )
    marked = cursor.rowcount
    cursor.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS {INDEX} ON sessions (trainer_id, session_date, session_time) "
        "WHERE status = 'Booked' AND NOT double_booked AND trainer_id IS NOT NULL"
    )
    if marked:
        logger.warning("existing double bookings marked (not deleted): %d", marked)
    return marked


def lock(cursor, slots):
    """Takes the lock of each (trainer_id, day) until the transaction ends, always in the same order (no deadlock)."""
    keys = sorted({(int(trainer), str(day)[:10]) for trainer, day in slots if trainer})
    for trainer, day in keys:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (LOCK_SPACE, f"{trainer}:{day}"))


def taken(lang=None):
    """The answer to a booking that lost the race (or that the rule refused)."""
    message = MESSAGES.get(lang) if lang else f"{MESSAGES['es']} / {MESSAGES['en']}"
    return HTTPException(status_code=409, detail={"code": "slot_taken", "message": message})


def is_taken(error):
    """True when a database error is the unique rule of this module refusing a second booking."""
    return isinstance(error, psycopg2.errors.UniqueViolation) and getattr(getattr(error, "diag", None), "constraint_name", None) == INDEX


def execute(cursor, query, args=(), lang=None):
    """cursor.execute that turns a refusal of the rule into the 409 slot_taken (the caller rolls back, as for any HTTPException)."""
    try:
        cursor.execute(query, args)
    except psycopg2.errors.UniqueViolation as error:
        if is_taken(error):
            raise taken(lang) from None
        raise


def duplicates(cursor, limit=50):
    """The trainer slots from today on that have more than one booking (sessions, and approved / confirmed trials): what the admin should
    look at. Only ids, dates, hours and the trainer's name. Nothing is changed."""
    cursor.execute(
        """
        WITH taken AS (
            SELECT trainer_id, session_date, to_char(session_time, 'HH24:MI') AS hour, 'session' AS kind, id, double_booked
            FROM sessions WHERE status = 'Booked' AND trainer_id IS NOT NULL AND session_date >= CURRENT_DATE
            UNION ALL
            SELECT trainer_id, session_date, LEFT(session_time::text, 5), 'trial', id, FALSE
            FROM trial_sessions
            WHERE LOWER(status) IN ('pending', 'approved', 'confirmed') AND trainer_id IS NOT NULL AND session_date >= CURRENT_DATE
        )
        SELECT t.trainer_id, COALESCE(tr.nome, ''), t.session_date, t.hour,
               json_agg(json_build_object('kind', t.kind, 'id', t.id, 'double_booked', t.double_booked) ORDER BY t.kind, t.id)
        FROM taken t LEFT JOIN trainers tr ON tr.id = t.trainer_id
        GROUP BY t.trainer_id, tr.nome, t.session_date, t.hour
        HAVING COUNT(*) > 1
        ORDER BY t.session_date, t.hour
        LIMIT %s
        """,
        (limit,),
    )
    return [{"trainer_id": trainer, "trainer": name, "date": str(day), "time": hour, "bookings": items}
            for trainer, name, day, hour, items in cursor.fetchall()]
