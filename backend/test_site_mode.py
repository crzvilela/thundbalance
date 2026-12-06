"""The site mode switch: landing only / full (backend/site_mode.py, docs/SITE_MODE.md). Every value here is fake.

    SITE_MODE=full python -m unittest test_site_mode -v      (the other suites run in full mode, see .github/workflows/ci.yml)
"""
import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

import admin_access
import admin_entry
import main
import site_mode
from database import get_connection

ADMIN = main.ADMIN_EMAIL or "admin@test-suite.example"          # the address the suite runs with (ADMIN_EMAIL): the routes were registered with it
ISS = f"https://securetoken.google.com/{main.FIREBASE_PROJECT_ID}"
TOKENS = {
    "t-admin": {"iss": ISS, "email": ADMIN, "sub": "uid-admin-fake", "email_verified": True},
    "t-client": {"iss": ISS, "email": "client@test-site-mode.example", "sub": "uid-client-fake", "email_verified": True},
}


def fake_verify(token, *args, **kwargs):
    if token in TOKENS:
        return dict(TOKENS[token])
    raise ValueError("invalid token")


def bearer(name):
    return {"Authorization": f"Bearer {name}"}


def saved_mode():
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("CREATE TABLE IF NOT EXISTS site_settings (key TEXT PRIMARY KEY, value TEXT, updated_at TIMESTAMP NOT NULL DEFAULT NOW())")
        cursor.execute("SELECT value FROM site_settings WHERE key = 'site_mode'")
        row = cursor.fetchone()
        conn.commit()
        return row[0] if row else None
    finally:
        conn.close()


def restore(value):
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if value is None:
            cursor.execute("DELETE FROM site_settings WHERE key = 'site_mode'")
        else:
            cursor.execute("INSERT INTO site_settings (key, value) VALUES ('site_mode', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (value,))
        conn.commit()
    finally:
        conn.close()
    site_mode.forget()


class SiteMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = saved_mode()
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        restore(cls.before)

    def setUp(self):
        admin_access.clear_guard()
        admin_entry.reset_limits()
        self.patches = [
            mock.patch.dict(os.environ, {"SITE_MODE": ""}),
            mock.patch.object(main, "ADMIN_EMAIL", ADMIN),
            mock.patch.object(main.id_token, "verify_firebase_token", side_effect=fake_verify),
            mock.patch.object(main.firebase_accounts, "ensure_not_revoked", return_value=None),
        ]
        for patch in self.patches:
            patch.start()
        main.app.dependency_overrides.pop(main.require_admin, None)
        restore(None)

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        restore(None)

    def set_mode(self, value):
        restore(value)

    # ----- the mode itself
    def test_the_default_is_landing_and_the_public_answer_has_only_the_mode(self):
        self.assertEqual(site_mode.mode(), "landing")
        answer = self.client.get("/site-mode")
        self.assertEqual((answer.status_code, answer.json()), (200, {"mode": "landing"}))
        self.set_mode("full")
        self.assertEqual(self.client.get("/site-mode").json(), {"mode": "full"})

    def test_the_environment_wins_over_the_saved_mode(self):
        self.set_mode("full")
        with mock.patch.dict(os.environ, {"SITE_MODE": "landing"}):
            self.assertEqual(site_mode.mode(), "landing")
            self.assertTrue(site_mode.from_environment())
        with mock.patch.dict(os.environ, {"SITE_MODE": "nonsense"}):
            self.assertEqual(site_mode.mode(), "full")                         # a wrong value is ignored

    # ----- landing mode: what is refused
    BLOCKED = [
        ("POST", "/users"), ("GET", "/users/email/someone%40test-site-mode.example"), ("GET", "/client/workflow"), ("GET", "/client/trial"),
        ("POST", "/client-requests"), ("PUT", "/me/language"), ("GET", "/me/export"), ("GET", "/me/reschedule-requests"), ("GET", "/sessions"),
        ("GET", "/sessions/user/1"), ("GET", "/profile/1"), ("PUT", "/profile/1"), ("GET", "/inbox"), ("GET", "/inbox/unread-count"),
        ("GET", "/trainer-area/me/summary"), ("POST", "/trial-sessions"), ("GET", "/schedule"), ("GET", "/available-trainers"),
        ("GET", "/pack-availability"), ("GET", "/calendar/feed/abc.ics"), ("GET", "/me/calendar-feed"), ("GET", "/trainer/1/available-times/2030-01-01"),
        ("GET", "/contact-messages"), ("GET", "/no-such-route"),
    ]

    def test_in_landing_mode_the_rest_is_the_same_404_as_a_route_that_does_not_exist(self):
        nothing = self.client.get("/__nothing_here__")
        self.assertEqual(nothing.status_code, 404)
        for headers in ({}, bearer("t-client"), bearer("t-admin")):
            for method, path in self.BLOCKED:
                if path in ("/trainer/1/available-times/2030-01-01", "/schedule", "/available-trainers", "/pack-availability") and headers == bearer("t-admin"):
                    continue                                                       # the administrator's panel uses these (next test)
                answer = self.client.request(method, path, headers=headers, json={} if method in ("POST", "PUT") else None)
                self.assertEqual(answer.status_code, 404, f"{method} {path} {list(headers)}")
                self.assertEqual(answer.json(), nothing.json(), f"{method} {path}")

    def test_the_availability_routes_of_the_panel_need_the_administrator_in_landing_mode(self):
        for path in ("/available-trainers?date=2030-01-01&time=09:00", "/pack-availability", "/schedule", "/trainer/1/available-times/2030-01-01"):
            self.assertEqual(self.client.get(path).status_code, 404, path)
            self.assertEqual(self.client.get(path, headers=bearer("t-client")).status_code, 404, path)
            self.assertEqual(self.client.get(path, headers=bearer("t-admin")).status_code, 200, path)

    # ----- landing mode: what is allowed
    def test_in_landing_mode_the_landing_the_contact_form_the_panel_and_the_links_with_a_token_work(self):
        for path in ("/health", "/site-mode", "/landing-page/content?version=published", "/pricing", "/features", "/trainers", "/legal", "/training-videos"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertEqual(self.client.get("/challenge").status_code, 200)
        self.assertEqual(self.client.post("/route-check", json={"segment": "zzzzzzzzzzzzzz"}).json(), {"match": False})
        self.assertEqual(self.client.post("/admin-entry/login", json={"segment": "zzzzzzzzzzzzzz", "password": "x"}).status_code, 401)
        self.assertEqual(self.client.post("/contact-messages", json={"name": "x"}).status_code, 422)        # reached the route (the body is incomplete)
        self.assertEqual(self.client.get("/me/roles", headers=bearer("t-client")).status_code, 200)
        self.assertEqual(self.client.get("/me/roles", headers=bearer("t-admin")).json()["is_admin"], True)
        for path in ("/trial-sessions/confirmation/not-a-token", "/reschedule-response/not-a-token"):
            in_landing = self.client.get(path)
            self.set_mode("full")
            self.assertEqual((in_landing.status_code, in_landing.json()), (self.client.get(path).status_code, self.client.get(path).json()), path)    # the route itself answers
            self.set_mode("landing")
        self.assertEqual(self.client.get("/admin/stats").status_code, 404)                                   # the panel's own shield: not signed in
        self.assertEqual(self.client.get("/admin/overview/today", headers=bearer("t-admin")).status_code, 200)

    def test_a_trial_link_with_a_token_reaches_its_route_in_landing_mode(self):
        self.assertTrue(site_mode.allowed("/trial-sessions/confirmation/abc"))
        self.assertTrue(site_mode.allowed("/trial-sessions/confirmation/abc/confirm", "POST"))
        self.assertTrue(site_mode.allowed("/reschedule-response/abc/accept", "POST"))
        self.assertFalse(site_mode.allowed("/trial-sessions", "POST"))
        self.assertFalse(site_mode.allowed("/contact-messages", "GET"))
        self.assertTrue(site_mode.allowed("/contact-messages", "POST"))
        self.assertTrue(site_mode.allowed("/anything", "OPTIONS"))

    # ----- full mode restores everything
    def test_in_full_mode_the_routes_answer_again(self):
        self.set_mode("full")
        self.assertEqual(self.client.get("/client/workflow").status_code, 401)             # reached the route: it asks for a token
        self.assertEqual(self.client.get("/schedule").status_code, 200)
        self.set_mode("landing")
        self.assertEqual(self.client.get("/client/workflow").status_code, 404)
        self.set_mode("full")
        self.assertEqual(self.client.get("/client/workflow").status_code, 401)

    # ----- the switch in the panel
    def test_the_administrator_changes_the_mode_and_it_is_audited(self):
        self.assertEqual(self.client.post("/admin/settings/site-mode", json={"mode": "full"}).status_code, 404)           # not the administrator
        self.assertEqual(self.client.post("/admin/settings/site-mode", json={"mode": "full"}, headers=bearer("t-client")).status_code, 404)
        answer = self.client.post("/admin/settings/site-mode", json={"mode": "full"}, headers=bearer("t-admin"))
        self.assertEqual((answer.status_code, answer.json()["mode"]), (200, "full"))
        self.assertEqual(self.client.get("/site-mode").json(), {"mode": "full"})
        self.assertEqual(self.client.post("/admin/settings/site-mode", json={"mode": "other"}, headers=bearer("t-admin")).status_code, 422)
        self.assertEqual(self.client.post("/admin/settings/site-mode", json={"mode": "full", "x": 1}, headers=bearer("t-admin")).status_code, 422)
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT detail FROM admin_audit_log WHERE action = 'site_mode' ORDER BY id DESC LIMIT 1")
            self.assertEqual(cursor.fetchone()[0], "landing->full")
            cursor.execute("DELETE FROM admin_audit_log WHERE action = 'site_mode' AND detail = 'landing->full'")
            conn.commit()
        finally:
            conn.close()
        with mock.patch.dict(os.environ, {"SITE_MODE": "landing"}):
            blocked = self.client.post("/admin/settings/site-mode", json={"mode": "full"}, headers=bearer("t-admin"))
            self.assertEqual((blocked.status_code, blocked.json()["detail"]["code"]), (409, "mode_from_env"))

    # ----- background jobs
    def test_the_background_jobs_pause_in_landing_mode_and_resume_in_full_mode(self):
        import calendar_reconcile
        import data_retention
        with mock.patch.object(calendar_reconcile, "enabled", return_value=True), mock.patch.object(calendar_reconcile.threading, "Thread") as thread:
            self.assertFalse(calendar_reconcile.maybe_reconcile())
            thread.assert_not_called()
        with mock.patch.object(data_retention, "run_daily", return_value={"ok": True}) as daily:
            self.assertIsNone(data_retention.run_safely())
            daily.assert_not_called()
            self.set_mode("full")
            self.assertEqual(data_retention.run_safely(), {"ok": True})
            daily.assert_called_once()


class BookingLink(unittest.TestCase):
    """The "Start now" link of the landing (content.booking): empty or https, up to 300 characters; the default is the Google Calendar page."""

    def check(self, booking):
        import landing_pricing
        landing_pricing.validate_content({"booking": booking})

    def test_the_default_is_the_google_calendar_page_and_it_is_valid(self):
        import landing_page_default
        booking = landing_page_default.DEFAULT_LANDING_CONTENT["booking"]
        self.assertTrue(booking["url"].startswith("https://calendar.google.com/calendar/appointments/schedules/"))
        self.assertEqual(booking["label"]["es"], "Empieza ahora")
        self.assertEqual(booking["label"]["ca"], "Comença ara")
        self.check(booking)

    def test_empty_and_https_are_accepted(self):
        self.check({"url": ""})
        self.check({"url": "https://example.test/book", "label": {"en": "Start now", "es": "Empieza ahora", "ca": "Comença ara"}})

    def test_anything_else_is_refused(self):
        from fastapi import HTTPException
        for url in ("http://example.test/x", "javascript:alert(1)", "//example.test/x", "https://", "https://a.test/ x", "https://a.test/" + "a" * 300, 5, ["https://a.test"]):
            with self.assertRaises(HTTPException, msg=str(url)[:40]) as caught:
                self.check({"url": url})
            self.assertEqual(caught.exception.status_code, 422)
        with self.assertRaises(HTTPException):
            self.check({"url": "https://a.test", "label": "<b>x</b>"})
        with self.assertRaises(HTTPException):
            self.check("https://a.test")


if __name__ == "__main__":
    unittest.main()
