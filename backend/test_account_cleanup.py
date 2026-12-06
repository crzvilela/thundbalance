"""The clean-up of test accounts (account_cleanup.py, docs/SITE_MODE.md). Every value here is fake; Firebase, Google Calendar and e-mail are replaced.

    ADMIN_EMAIL=admin@test-suite.example SITE_MODE=full python -m unittest test_account_cleanup -v

Only the accounts created here (domain @test-cleanup.example) are ever selected: the tests never ask to delete anything else.
"""
import io
import json
import unittest
import zipfile
from datetime import date, timedelta
from unittest import mock

from fastapi.testclient import TestClient

import account_cleanup
import admin_entry
import client_lifecycle
import main
import plans_schema
import testsafety
from database import get_connection

DOMAIN = "@test-cleanup.example"
ADMIN = f"boss-admin{DOMAIN}"                      # a fake administrator of its own: never a real address of the local database
ADMIN_UID = "uid-admin-fake"
CLAIMS = {"sub": ADMIN_UID, "email": ADMIN}


class Gone(Exception):
    pass


class Cleanup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        testsafety.require_local_database()
        main.ensure_client_lifecycle_columns()
        main.ensure_calendar_sync_columns()
        main.ensure_calendar_feed_columns()
        main.ensure_session_pack_column()
        main.ensure_trial_session_fields()
        main.ensure_email_log_table()
        account_cleanup.ensure_tables()
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT id FROM trainers WHERE active ORDER BY id LIMIT 1")
        cls.trainer_id = cur.fetchone()[0]
        cur.execute(f"INSERT INTO plans (nome, {plans_schema.price_column(cur)}, duracao_meses, duration_weeks) VALUES ('TEST cleanup', 0, 1, 1) RETURNING id")
        cls.plan_id = cur.fetchone()[0]
        conn.commit()
        conn.close()
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        cls.wipe()
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_plans WHERE plan_id = %s", (cls.plan_id,))
        cur.execute("DELETE FROM plans WHERE id = %s", (cls.plan_id,))
        conn.commit()
        conn.close()
        main.app.dependency_overrides.pop(main.require_admin, None)

    @classmethod
    def wipe(cls):
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT id FROM users WHERE email LIKE %s", (f"%{DOMAIN}",))
        ids = [row[0] for row in cur.fetchall()]
        cur.execute("DELETE FROM user_plans WHERE plan_id IN (SELECT id FROM plans WHERE nome = 'TEST cleanup')")
        if ids:
            cur.execute("DELETE FROM sessions WHERE user_id = ANY(%s)", (ids,))
            cur.execute("DELETE FROM client_requests WHERE user_id = ANY(%s)", (ids,))
            cur.execute("DELETE FROM client_erasure_pending WHERE client_id = ANY(%s)", (ids,))
            cur.execute("DELETE FROM users WHERE id = ANY(%s)", (ids,))
        cur.execute("DELETE FROM users WHERE email = %s", (f"boss{DOMAIN}",))
        cur.execute("DELETE FROM trial_sessions WHERE email LIKE %s", (f"%{DOMAIN}",))
        cur.execute("DELETE FROM contact_messages WHERE email LIKE %s", (f"%{DOMAIN}",))
        cur.execute("DELETE FROM email_log WHERE destinatario LIKE %s", (f"%{DOMAIN}",))
        cur.execute("DELETE FROM account_cleanup_items")
        cur.execute("DELETE FROM account_cleanup_runs")
        cur.execute("DELETE FROM account_cleanup_state")
        conn.commit()
        conn.close()

    def setUp(self):
        self.wipe()
        self.firebase = {"uid-ana": True, "uid-ben": True, "uid-admin-fake": True}
        self.firebase_down = False
        self.events = []
        self.sent = []

        def find_uid(uid, email):
            if self.firebase_down:
                raise client_lifecycle.accounts.AccountError("down")
            return uid if uid in self.firebase else None

        def delete_account(uid):
            if self.firebase_down:
                raise client_lifecycle.accounts.AccountError("down")
            return self.firebase.pop(uid, None) is not None

        def delete_event(event_id, notify=False):
            if event_id in self.events:
                raise Gone()
            self.events.append(event_id)

        self.patches = [
            mock.patch.object(client_lifecycle.accounts, "find_uid", side_effect=find_uid),
            mock.patch.object(client_lifecycle.accounts, "delete_account", side_effect=delete_account),
            mock.patch.object(client_lifecycle.google_calendar, "delete_calendar_event", side_effect=delete_event),
            mock.patch.object(client_lifecycle.google_calendar, "http_status", side_effect=lambda error: 404 if isinstance(error, Gone) else None),
            mock.patch.object(main, "ADMIN_EMAIL", ADMIN),
            mock.patch.object(admin_entry, "admin_uid", return_value=ADMIN_UID),
            mock.patch("emails.transport.send_email_async", side_effect=lambda *a, **k: self.sent.append(("async", a[:1]))),
            mock.patch("emails.transport.send_email", side_effect=lambda *a, **k: self.sent.append(("sync", a[:1]))),
            mock.patch.object(account_cleanup, "LAUNCH", side_effect=lambda target: target()),
        ]
        for patch in self.patches:
            patch.start()
        main.app.dependency_overrides[main.require_admin] = lambda: CLAIMS
        self.ana = self.make("Ana Prueba", f"ana{DOMAIN}", "uid-ana", "evt-ana")
        self.ben = self.make("Ben Prueba", f"ben{DOMAIN}", "uid-ben", "evt-ben", "11:00")
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("INSERT INTO users (nome, email, firebase_uid) VALUES ('Boss Admin', %s, %s) RETURNING id", (ADMIN, ADMIN_UID))
        self.admin_id = cur.fetchone()[0]
        cur.execute("INSERT INTO contact_messages (name, email, message) VALUES ('Someone', %s, 'hello') ", (f"nobody{DOMAIN}",))
        cur.execute("INSERT INTO contact_messages (name, email, message) VALUES ('Ana', %s, 'hello') ", (f"ana{DOMAIN}",))
        conn.commit()
        conn.close()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        main.app.dependency_overrides.pop(main.require_admin, None)
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM users WHERE id = %s AND firebase_uid = %s", (self.admin_id, ADMIN_UID))
        conn.commit()
        conn.close()
        self.wipe()

    def make(self, name, email, uid, event, hour='10:00'):
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("INSERT INTO users (nome, email, firebase_uid) VALUES (%s, %s, %s) RETURNING id", (name, email, uid))
        user_id = cur.fetchone()[0]
        cur.execute("INSERT INTO user_plans (user_id, plan_id, active) VALUES (%s, %s, TRUE) RETURNING id", (user_id, self.plan_id))
        pack = cur.fetchone()[0]
        day = date.today() + timedelta(days=5)
        cur.execute(
            "INSERT INTO sessions (user_id, trainer_id, session_date, session_time, status, session_number, google_event_id, user_plan_id) "
            "VALUES (%s, %s, %s, %s, 'Booked', '1/1', %s, %s)", (user_id, self.trainer_id, day, hour, event, pack))
        conn.commit()
        conn.close()
        return user_id

    def scalar(self, sql, *args):
        conn = get_connection()
        cur = conn.cursor()
        cur.execute(sql, args)
        value = cur.fetchone()[0]
        conn.close()
        return value

    def users_left(self, *ids):
        return self.scalar("SELECT COUNT(*) FROM users WHERE id = ANY(%s)", list(ids))

    def backup_and_confirm(self):
        self.assertEqual(self.client.get("/admin/account-cleanup/backup").status_code, 200)
        return self.client.post("/admin/account-cleanup/confirm-backup", json={"confirm": True})

    def execute(self, ids, word="BORRAR", backup=True):
        return self.client.post("/admin/account-cleanup/execute", json={"ids": ids, "confirm_word": word, "confirm_backup": backup})

    # ----- the list and the copy
    def test_the_preview_lists_the_right_accounts_shortened_and_never_the_administrator(self):
        answer = self.client.get("/admin/account-cleanup/preview").json()
        ids = [item["id"] for item in answer["accounts"]]
        self.assertIn(self.ana, ids)
        self.assertIn(self.ben, ids)
        self.assertNotIn(self.admin_id, ids)
        ana = next(item for item in answer["accounts"] if item["id"] == self.ana)
        self.assertEqual((ana["name"], ana["email"]), ("Ana P.", f"a***{DOMAIN}"))
        self.assertEqual((ana["packs"], ana["sessions"], ana["calendar_events"]), (1, 1, 1))
        self.assertEqual(ana["first_date"], ana["last_date"])
        self.assertNotIn(f"ana{DOMAIN}", json.dumps(answer))
        self.assertGreaterEqual(answer["kept"]["contact_messages"], 1)                # at least the one of nobody{DOMAIN}
        self.assertEqual(answer["kept"]["contact_messages_deleted_with_accounts"], 1)

    def test_the_backup_is_a_zip_with_the_page_and_the_json_of_each_client_and_not_the_administrator(self):
        response = self.client.get("/admin/account-cleanup/backup")
        self.assertEqual((response.status_code, response.headers["content-type"]), (200, "application/zip"))
        self.assertIn("no-store", response.headers["cache-control"])
        names = zipfile.ZipFile(io.BytesIO(response.content)).namelist()
        for client_id in (self.ana, self.ben):
            self.assertIn(f"cliente-{client_id}/datos.html", names)
            self.assertIn(f"cliente-{client_id}/datos.json", names)
        self.assertFalse([name for name in names if name.startswith(f"cliente-{self.admin_id}/")])
        data = json.loads(zipfile.ZipFile(io.BytesIO(response.content)).read(f"cliente-{self.ana}/datos.json"))
        self.assertEqual(data["profile"]["name"], "Ana Prueba")

    # ----- the safety steps
    def test_execution_is_refused_without_the_confirmed_copy_or_without_the_word(self):
        answer = self.execute([self.ana])
        self.assertEqual((answer.status_code, answer.json()["detail"]["code"]), (409, "backup_required"))
        self.client.get("/admin/account-cleanup/backup")                              # made but not confirmed
        self.assertEqual(self.execute([self.ana]).json()["detail"]["code"], "backup_required")
        self.assertEqual(self.client.post("/admin/account-cleanup/confirm-backup", json={"confirm": False}).status_code, 422)
        self.assertEqual(self.backup_and_confirm().status_code, 200)
        self.assertEqual(self.execute([self.ana], backup=False).json()["detail"]["code"], "backup_required")
        for word in ("", "borrar", "BORRAR ", "ELIMINAR"):
            answer = self.execute([self.ana], word=word)
            self.assertEqual((answer.status_code, answer.json()["detail"]["code"]), (422, "confirmation_required"), word)
        self.assertEqual(self.users_left(self.ana, self.ben), 2)

    def test_the_confirmation_needs_the_copy_to_have_been_made(self):
        answer = self.client.post("/admin/account-cleanup/confirm-backup", json={"confirm": True})
        self.assertEqual((answer.status_code, answer.json()["detail"]["code"]), (409, "backup_missing"))

    def test_a_new_copy_must_be_confirmed_again(self):
        self.backup_and_confirm()
        self.client.get("/admin/account-cleanup/backup")
        self.assertEqual(self.execute([self.ana]).json()["detail"]["code"], "backup_required")

    def test_nothing_runs_when_the_administrator_is_not_known(self):
        self.backup_and_confirm()
        with mock.patch.object(main, "ADMIN_EMAIL", ""):
            for method, path in (("get", "/admin/account-cleanup/preview"), ("get", "/admin/account-cleanup/backup")):
                answer = getattr(self.client, method)(path)
                self.assertEqual((answer.status_code, answer.json()["detail"]["code"]), (409, "admin_not_configured"), path)
            self.assertEqual(self.execute([self.ana]).json()["detail"]["code"], "admin_not_configured")
        with mock.patch.object(admin_entry, "admin_uid", return_value=None):
            self.assertEqual(self.client.get("/admin/account-cleanup/preview").json()["detail"]["code"], "admin_unresolved")
            self.assertEqual(self.execute([self.ana]).json()["detail"]["code"], "admin_unresolved")
        self.assertEqual(self.users_left(self.ana, self.ben), 2)

    # ----- the deletion
    def test_the_selected_accounts_go_with_their_events_and_the_rest_stays(self):
        self.backup_and_confirm()
        answer = self.execute([self.ana])
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(self.users_left(self.ana), 0)
        self.assertEqual(self.users_left(self.ben, self.admin_id), 2)                  # not selected / the administrator
        self.assertEqual(self.events, ["evt-ana"])
        self.assertNotIn("uid-ana", self.firebase)
        self.assertIn("uid-ben", self.firebase)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM contact_messages WHERE email = %s", f"ana{DOMAIN}"), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM contact_messages WHERE email = %s", f"nobody{DOMAIN}"), 1)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM sessions WHERE user_id = %s", self.ben), 1)

    def test_the_final_report_counts_right(self):
        self.backup_and_confirm()
        self.execute([self.ana, self.ben])
        run = self.client.get("/admin/account-cleanup/status").json()["run"]
        self.assertEqual((run["status"], run["total"], run["done"], run["failed"], run["failures"]), ("done", 2, 2, 0, []))
        self.assertFalse(run["resumable"])

    def test_nobody_is_emailed_and_the_calendar_is_not_asked_to_notify(self):
        self.backup_and_confirm()
        self.execute([self.ana, self.ben])
        self.assertEqual(self.sent, [])
        for call in client_lifecycle.google_calendar.delete_calendar_event.call_args_list:
            self.assertFalse(call.kwargs.get("notify", False))

    def test_the_administrator_is_never_deleted_even_when_selected_by_mistake(self):
        self.backup_and_confirm()
        answer = self.execute([self.admin_id, self.ana])
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(self.users_left(self.admin_id), 1)
        self.assertIn(ADMIN_UID, self.firebase)
        self.assertEqual(self.users_left(self.ana), 0)
        self.assertEqual(answer.json()["excluded"], 1)
        only_admin = self.execute([self.admin_id])
        self.assertEqual((only_admin.status_code, only_admin.json()["message"]), (200, "nothing_to_delete"))
        self.assertEqual(self.users_left(self.admin_id), 1)

    def test_the_administrator_is_protected_by_uid_too(self):
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("UPDATE users SET email = %s WHERE id = %s", (f"boss{DOMAIN}", self.admin_id))      # an address that is not ADMIN_EMAIL, the same login
        conn.commit()
        conn.close()
        self.backup_and_confirm()
        ids = [item["id"] for item in self.client.get("/admin/account-cleanup/preview").json()["accounts"]]
        self.assertNotIn(self.admin_id, ids)
        self.execute([self.admin_id, self.ana])
        self.assertEqual(self.users_left(self.admin_id), 1)
        self.assertEqual(self.users_left(self.ana), 0)

    def test_a_worker_that_meets_the_administrator_in_its_list_refuses_to_delete(self):
        self.backup_and_confirm()
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("INSERT INTO account_cleanup_runs (total, admin_uid) VALUES (1, 'x') RETURNING id")
        run_id = cur.fetchone()[0]
        cur.execute("INSERT INTO account_cleanup_items (run_id, client_id) VALUES (%s, %s)", (run_id, self.admin_id))
        conn.commit()
        conn.close()
        account_cleanup.work(run_id, CLAIMS, lambda: ADMIN)
        self.assertEqual(self.users_left(self.admin_id), 1)
        run = self.client.get("/admin/account-cleanup/status").json()["run"]
        self.assertEqual((run["done"], run["failed"], run["failures"]), (0, 1, [{"id": self.admin_id, "reason": "protected"}]))

    def test_deleting_twice_is_safe_and_does_nothing_the_second_time(self):
        self.backup_and_confirm()
        self.execute([self.ana])
        events_before, calls = list(self.events), client_lifecycle.google_calendar.delete_calendar_event.call_count
        answer = self.execute([self.ana])
        self.assertEqual((answer.status_code, answer.json()["message"]), (200, "nothing_to_delete"))
        self.assertEqual(self.events, events_before)
        self.assertEqual(client_lifecycle.google_calendar.delete_calendar_event.call_count, calls)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM account_cleanup_runs"), 1)

    def test_a_failure_half_way_leaves_a_consistent_state_and_repeating_finishes(self):
        self.backup_and_confirm()
        self.firebase_down = True
        answer = self.execute([self.ana, self.ben])
        self.assertEqual(answer.status_code, 200)
        run = self.client.get("/admin/account-cleanup/status").json()["run"]
        self.assertEqual((run["status"], run["done"], run["failed"]), ("partial", 0, 2))
        self.assertEqual({item["reason"] for item in run["failures"]}, {"firebase"})            # where it stopped, nothing personal
        self.assertTrue(run["resumable"])
        self.assertEqual(self.users_left(self.ana, self.ben), 2)                                 # the profile goes last: still repeatable
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM sessions WHERE user_id = ANY(%s)", [self.ana, self.ben]), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM client_erasure_pending WHERE client_id = ANY(%s)", [self.ana, self.ben]), 2)
        self.firebase_down = False
        again = self.execute([])                                                                 # the repeat continues the same run
        self.assertEqual(again.status_code, 200)
        run = self.client.get("/admin/account-cleanup/status").json()["run"]
        self.assertEqual((run["status"], run["done"], run["failed"], run["resumable"]), ("done", 2, 0, False))
        self.assertEqual(self.users_left(self.ana, self.ben), 0)
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM account_cleanup_runs"), 1)

    def test_the_landing_the_trainers_and_the_catalogue_stay(self):
        before = {
            "trainers": self.scalar("SELECT COUNT(*) FROM trainers"),
            "plans": self.scalar("SELECT COUNT(*) FROM plans"),
            "audit": self.scalar("SELECT COUNT(*) FROM admin_audit_log"),
        }
        landing = self.scalar("SELECT COUNT(*) FROM landing_page_content") if self.has_table("landing_page_content") else 0
        self.backup_and_confirm()
        self.execute([self.ana, self.ben])
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM trainers"), before["trainers"])
        self.assertEqual(self.scalar("SELECT COUNT(*) FROM plans"), before["plans"])
        self.assertGreater(self.scalar("SELECT COUNT(*) FROM admin_audit_log"), before["audit"])      # only added to
        if self.has_table("landing_page_content"):
            self.assertEqual(self.scalar("SELECT COUNT(*) FROM landing_page_content"), landing)

    def has_table(self, name):
        return bool(self.scalar("SELECT to_regclass(%s) IS NOT NULL", name))

    def test_the_audit_log_holds_only_the_action_counts_and_the_short_uid(self):
        self.backup_and_confirm()
        self.execute([self.ana])
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT admin_uid, action, client_id, outcome, detail FROM admin_audit_log WHERE action LIKE 'account_cleanup%' ORDER BY id DESC LIMIT 5")
        rows = cur.fetchall()
        conn.close()
        self.assertEqual({row[1] for row in rows}, {"account_cleanup_backup", "account_cleanup_start", "account_cleanup_end"})
        for admin_uid, _action, client_id, _outcome, detail in rows:
            self.assertEqual(admin_uid, ADMIN_UID[:6])
            self.assertIsNone(client_id)
            self.assertNotIn(DOMAIN, str(detail))
            self.assertNotIn("Ana", str(detail))
        self.assertIn("accounts=1", next(row[4] for row in rows if row[1] == "account_cleanup_start"))

    # ----- who may call it
    def test_only_the_administrator_reaches_it(self):
        main.app.dependency_overrides.pop(main.require_admin, None)
        for method, path, body in (
            ("get", "/admin/account-cleanup/status", None), ("get", "/admin/account-cleanup/preview", None), ("get", "/admin/account-cleanup/backup", None),
            ("post", "/admin/account-cleanup/confirm-backup", {"confirm": True}),
            ("post", "/admin/account-cleanup/execute", {"ids": [self.ana], "confirm_word": "BORRAR", "confirm_backup": True}),
        ):
            answer = getattr(self.client, method)(path, **({"json": body} if body is not None else {}))
            self.assertIn(answer.status_code, (401, 403, 404), path)
        self.assertEqual(self.users_left(self.ana, self.ben), 2)


if __name__ == "__main__":
    unittest.main()
