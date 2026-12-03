# One booking per trainer, day and hour

`backend/slot_guard.py`. Before, "is the trainer free?" and the write that followed were two separate steps: two requests at the same instant
(two packs, a pack and a moved session, a restored session...) could both see the hour free and both take it.

## The three parts

1. **Database rule.** A unique index `sessions_one_per_trainer_slot` on `sessions (trainer_id, session_date, session_time)` for the booked
   sessions (`status = 'Booked'`, `NOT double_booked`). PostgreSQL refuses a second booking whatever path tries it; the whole transaction is
   undone. Google events are only created after the commit, so nothing is left behind.
2. **The only exception: "Crear igualmente".** When the admin creates a pack on a busy trainer (`allow_conflicts`), those sessions get
   `double_booked = TRUE` and the rule does not count them. Nothing else sets it; moving or restoring a session sets it back to `FALSE`.
3. **Lock per trainer and day** (`pg_advisory_xact_lock`) taken before checking and writing in every path that books a trainer: pack creation,
   moving a session (approval, the client accepting a proposal, the admin), restoring a cancelled session and approving a trial. Trials live in
   another table that the index can not see; with the lock, the paths take turns.

A refused booking answers **409** `{"code": "slot_taken", "message": ...}` in the language asked (ES / EN / CA; the admin gets ES / EN).

## Double bookings that already existed

When the rule is created (once, at start-up, idempotent), every booking after the first of a slot is **marked** `double_booked`, never
deleted. The admin sees every trainer hour from today on with more than one booking (sessions and approved / confirmed trials):

* **Hoy** (Overview): the warning "N hora(s) de entrenador reservada(s) dos veces" (`double_bookings` in `/admin/overview/today`);
* **Estado del sistema**: the list (`GET /admin/double-bookings`), the ones made on purpose marked "elegida". Moving or cancelling is done
  from the calendar, as always.

Not covered: a trial put back from Google Calendar (`calendar_reconcile.py`) is restored as it was, without the lock.
