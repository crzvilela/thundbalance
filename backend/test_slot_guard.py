"""One booking per trainer, day and hour (slot_guard.py):

    python -m unittest test_slot_guard -v

Two requests at the same moment can not both take a trainer's hour; the only double bookings are the ones the admin chooses ("Crear
igualmente"); existing double bookings are marked, listed and never deleted; a refused booking answers 409 slot_taken in the language asked.
"""
import threading
import time
import unittest
from datetime import date, timedelta

import psycopg2
import testsafety
from fastapi import HTTPException
from fastapi.testclient import TestClient

import admin_overview
import main
import slot_guard
from availability import has_conflict
from database import get_connection

TRAINER = "TEST Slot Guard"


def weekday(offset):
    day = date.today() + timedelta(days=offset)
    while day.weekday() > 4:
        day += timedelta(days=1)
    return day


def sql(query, args=()):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(query, args or None)
    rows = cur.fetchall() if cur.description else []
    conn.commit()
    conn.close()
    return rows


class SlotGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        testsafety.require_local_database()
        conn = get_connection()
        cur = conn.cursor()
        slot_guard.ensure_schema(cur)
        conn.commit()
        conn.close()
        sql("DELETE FROM sessions WHERE trainer_id IN (SELECT id FROM trainers WHERE nome = %s)", (TRAINER,))
        sql("DELETE FROM trainers WHERE nome = %s", (TRAINER,))
        cls.trainer = sql("INSERT INTO trainers (nome, email, active) VALUES (%s, 'slot.guard@test-slots.example', TRUE) RETURNING id", (TRAINER,))[0][0]
        sql("DELETE FROM users WHERE firebase_uid = 'uid-slot-guard'")
        cls.user = sql("INSERT INTO users (firebase_uid, nome, email) VALUES ('uid-slot-guard', 'Slot Guard', 'slot.client@test-slots.example') RETURNING id")[0][0]

    @classmethod
    def tearDownClass(cls):
        sql("DELETE FROM sessions WHERE trainer_id = %s", (cls.trainer,))
        sql("DELETE FROM trainers WHERE id = %s", (cls.trainer,))
        sql("DELETE FROM users WHERE id = %s", (cls.user,))

    def setUp(self):
        sql("DELETE FROM sessions WHERE trainer_id = %s", (self.trainer,))
        self.day = weekday(20)

    def book(self, cursor, double=False, hour="10:00"):
        slot_guard.execute(
            cursor,
            "INSERT INTO sessions (user_id, trainer_id, session_date, session_time, status, double_booked) VALUES (%s, %s, %s, %s, 'Booked', %s) RETURNING id",
            (self.user, self.trainer, self.day, hour, double), lang="ca",
        )
        return cursor.fetchone()[0]

    def test_a_second_booking_of_the_same_trainer_and_hour_is_refused_by_the_database_whatever_the_path(self):
        conn = get_connection()
        cur = conn.cursor()
        try:
            self.book(cur)
            with self.assertRaises(HTTPException) as caught:
                self.book(cur)
            conn.rollback()
        finally:
            conn.close()
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(caught.exception.detail["code"], "slot_taken")
        self.assertIn("ocupat", caught.exception.detail["message"])                         # the language asked (Catalan here)
        self.assertEqual(sql("SELECT COUNT(*) FROM sessions WHERE trainer_id = %s", (self.trainer,))[0][0], 0)   # all undone

    def test_the_messages_exist_in_three_languages(self):
        for lang, word in (("es", "ocupado"), ("en", "taken"), ("ca", "ocupat")):
            self.assertIn(word, slot_guard.taken(lang).detail["message"])
        self.assertIn(" / ", slot_guard.taken().detail["message"])                         # the admin: Spanish / English

    def test_two_requests_at_the_same_moment_only_one_books_the_hour(self):
        results = []
        barrier = threading.Barrier(2)

        def attempt():
            conn = get_connection()
            cur = conn.cursor()
            try:
                barrier.wait()
                slot_guard.lock(cur, [(self.trainer, self.day)])
                if has_conflict(cur, self.trainer, self.day, "11:00"):            # the check the real paths make, now under the lock
                    results.append("busy")
                    conn.rollback()
                    return
                time.sleep(0.2)                                                # a slow request: the other one waits for the lock
                self.book(cur, hour="11:00")
                conn.commit()
                results.append("booked")
            except HTTPException as error:
                conn.rollback()
                results.append(error.detail["code"])
            finally:
                conn.close()

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["booked", "busy"])
        self.assertEqual(sql("SELECT COUNT(*) FROM sessions WHERE trainer_id = %s AND session_time = '11:00'", (self.trainer,))[0][0], 1)

    def test_even_without_the_lock_the_database_keeps_one_booking(self):
        results = []
        barrier = threading.Barrier(2)

        def attempt():
            conn = get_connection()
            cur = conn.cursor()
            try:
                barrier.wait()
                self.book(cur, hour="12:00")
                time.sleep(0.2)
                conn.commit()
                results.append("booked")
            except HTTPException as error:
                conn.rollback()
                results.append(error.detail["code"])
            finally:
                conn.close()

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["booked", "slot_taken"])

    def test_crear_igualmente_is_the_only_way_to_double_book_and_it_is_marked_and_listed(self):
        conn = get_connection()
        cur = conn.cursor()
        try:
            first = self.book(cur)
            second = self.book(cur, double=True)                           # what packs.create_pack writes with allow_conflicts on a busy trainer
            conn.commit()
            found = [item for item in slot_guard.duplicates(cur) if item["trainer_id"] == self.trainer]
        finally:
            conn.close()
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["date"], found[0]["time"]), (str(self.day), "10:00"))
        self.assertEqual({(b["id"], b["double_booked"]) for b in found[0]["bookings"]}, {(first, False), (second, True)})

    def test_existing_double_bookings_are_marked_never_deleted_when_the_rule_is_created(self):
        sql(f"DROP INDEX IF EXISTS {slot_guard.INDEX}")
        try:
            ids = [sql("INSERT INTO sessions (user_id, trainer_id, session_date, session_time, status) VALUES (%s, %s, %s, '09:00', 'Booked') RETURNING id",
                       (self.user, self.trainer, self.day))[0][0] for _ in range(3)]
        finally:
            conn = get_connection()
            cur = conn.cursor()
            marked = slot_guard.ensure_schema(cur)
            conn.commit()
            conn.close()
        self.assertGreaterEqual(marked, 2)
        rows = dict(sql("SELECT id, double_booked FROM sessions WHERE id = ANY(%s)", (ids,)))
        self.assertEqual(rows, {ids[0]: False, ids[1]: True, ids[2]: True})                  # the first keeps the hour, nothing deleted
        self.assertTrue(sql("SELECT 1 FROM pg_indexes WHERE indexname = %s", (slot_guard.INDEX,)))

    def test_a_moved_session_follows_the_rule_again(self):
        conn = get_connection()
        cur = conn.cursor()
        try:
            self.book(cur, hour="14:00")
            double = self.book(cur, hour="15:00", double=True)
            conn.commit()
            with self.assertRaises(HTTPException) as caught:          # moving the double one onto a taken hour: refused, even marked
                slot_guard.execute(cur, "UPDATE sessions SET session_time = '14:00', double_booked = FALSE WHERE id = %s", (double,))
            conn.rollback()
        finally:
            conn.close()
        self.assertEqual(caught.exception.detail["code"], "slot_taken")

    def test_the_admin_sees_the_double_bookings_on_the_overview_and_in_a_list(self):
        conn = get_connection()
        cur = conn.cursor()
        try:
            self.book(cur)
            self.book(cur, double=True)
            conn.commit()
        finally:
            conn.close()
        main.app.dependency_overrides[main.require_admin] = lambda: {"email": main.ADMIN_EMAIL, "sub": "uid-admin"}
        self.addCleanup(main.app.dependency_overrides.clear)
        admin_overview.clear_cache()
        http = TestClient(main.app)
        self.assertGreaterEqual(http.get("/admin/overview/today").json()["double_bookings"], 1)
        items = http.get("/admin/double-bookings").json()["items"]
        self.assertIn(TRAINER, [item["trainer"] for item in items])
        main.app.dependency_overrides.clear()
        self.assertEqual(http.get("/admin/double-bookings").status_code, 404)        # nobody else: the admin paths do not exist for them

    def test_the_rule_is_a_real_database_constraint(self):
        conn = get_connection()
        cur = conn.cursor()
        try:
            cur.execute("INSERT INTO sessions (user_id, trainer_id, session_date, session_time, status) VALUES (%s, %s, %s, '16:00', 'Booked')",
                        (self.user, self.trainer, self.day))
            with self.assertRaises(psycopg2.errors.UniqueViolation) as caught:
                cur.execute("INSERT INTO sessions (user_id, trainer_id, session_date, session_time, status) VALUES (%s, %s, %s, '16:00', 'Booked')",
                            (self.user, self.trainer, self.day))
            self.assertTrue(slot_guard.is_taken(caught.exception))
        finally:
            conn.rollback()
            conn.close()


if __name__ == "__main__":
    unittest.main()
