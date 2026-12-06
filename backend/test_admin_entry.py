"""The entry to the panel by the secret path + the panel password (backend/admin_entry.py, docs/ADMIN_ACCESS.md).

    python -m unittest test_admin_entry -v

Every value here is FAKE (path, passwords, uid, address). The local database is used; the row of admin_credentials that was there before is put
back afterwards, and the rows these tests add to the audit are removed.
"""
import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

import admin_access
import admin_entry
import main
from database import get_connection

FAKE_PATH = "fakeentry0123a"
OTHER_PATH = "fakeentry0123b"
FAKE_PASSWORD = "Fake-Entry-Pw-7391-Kq!x"
FAKE_UID = "uid-admin-entry-fake"
ADMIN = "boss@test-admin-entry.example"
ISS = f"https://securetoken.google.com/{main.FIREBASE_PROJECT_ID}"


def _snapshot():
    admin_entry.ensure_table()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT password_hash, bootstrap_hash FROM admin_credentials WHERE id = 1")
        row = cursor.fetchone()
        cursor.execute("SELECT COALESCE(MAX(id), 0) FROM admin_audit_log")
        return row, cursor.fetchone()[0]
    finally:
        conn.close()


def _restore(row, last_audit):
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM admin_credentials")
        if row:
            cursor.execute("INSERT INTO admin_credentials (id, password_hash, bootstrap_hash) VALUES (1, %s, %s)", row)
        cursor.execute("DELETE FROM admin_audit_log WHERE id > %s AND action = ANY(%s)", (last_audit, list(admin_entry.AUDIT_ACTIONS)))
        conn.commit()
    finally:
        conn.close()


class AdminEntry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved, cls.last_audit = _snapshot()
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        _restore(cls.saved, cls.last_audit)
        admin_entry.reset_limits()

    def setUp(self):
        admin_entry.reset_limits()
        admin_access.clear_guard()
        admin_entry._store(admin_entry.HASHER.hash(FAKE_PASSWORD))
        self.patches = [
            mock.patch.dict(os.environ, {"ADMIN_ENTRY_PATH": FAKE_PATH}),
            mock.patch.object(main, "ADMIN_EMAIL", ADMIN),
            mock.patch.object(admin_entry, "FAIL_DELAY_SECONDS", 0),
            mock.patch.object(admin_entry.firebase_accounts, "get_user_by_email", return_value={"uid": FAKE_UID, "email_verified": True, "disabled": False}),
            mock.patch.object(admin_entry.firebase_accounts, "custom_token", return_value="fake-custom-token"),
        ]
        for patch in self.patches:
            patch.start()
        self.checked = mock.patch.object(admin_entry.challenge, "check_and_use", return_value=None)
        self.challenge_calls = self.checked.start()

    def tearDown(self):
        self.checked.stop()
        for patch in reversed(self.patches):
            patch.stop()
        admin_entry.reset_limits()

    def login(self, segment=FAKE_PATH, password=FAKE_PASSWORD, **extra):
        return self.client.post("/admin-entry/login", json={"segment": segment, "password": password, **extra})

    # ----- the path
    def test_the_environment_path_wins_and_route_check_answers_the_same_shape(self):
        self.assertEqual(admin_access.current_path(), FAKE_PATH)
        self.assertTrue(admin_access.path_from_env())
        self.assertEqual(self.client.post("/route-check", json={"segment": FAKE_PATH}).json(), {"match": True})
        self.assertEqual(self.client.post("/route-check", json={"segment": OTHER_PATH}).json(), {"match": False})
        with mock.patch.dict(os.environ, {"ADMIN_ENTRY_PATH": "Not-Valid!"}):
            self.assertFalse(admin_access.path_from_env())                     # a wrong value is ignored: the database path is used
        with self.assertRaises(admin_access.PathFromEnvironment):
            admin_access.rotate()

    # ----- the login
    def test_a_right_path_and_password_give_a_custom_token_and_are_audited(self):
        response = self.login()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"token": "fake-custom-token"})
        admin_entry.firebase_accounts.custom_token.assert_called_once_with(FAKE_UID, {admin_entry.CLAIM: "password"})
        last = admin_entry.recent_accesses(1)[0]
        self.assertEqual((last["action"], last["outcome"]), ("admin_entry_login", "ok"))
        self.assertRegex(last["ip"], r"^[0-9a-f]{10}$")                        # a short hash, never the address

    def test_a_wrong_path_and_a_wrong_password_get_the_very_same_answer(self):
        wrong_path = self.login(segment=OTHER_PATH)
        admin_entry.reset_limits()
        wrong_password = self.login(password="Another-Fake-Pw-2025-zz")
        self.assertEqual(wrong_path.status_code, 401)
        self.assertEqual((wrong_path.status_code, wrong_path.json(), wrong_path.headers.get("content-length")),
                         (wrong_password.status_code, wrong_password.json(), wrong_password.headers.get("content-length")))
        text = wrong_path.text + wrong_password.text
        for secret in (FAKE_PATH, FAKE_PASSWORD, FAKE_UID):
            self.assertNotIn(secret, text)

    def test_the_hash_is_checked_even_when_the_path_is_wrong(self):
        with mock.patch.object(admin_entry, "_verify", wraps=admin_entry._verify) as verify:
            self.login(segment=OTHER_PATH)
        verify.assert_called_once()

    def test_the_challenge_is_required_from_the_second_attempt(self):
        self.login(password="Wrong-Fake-Pw-1234-abcd")
        self.challenge_calls.assert_not_called()
        self.login(password="Wrong-Fake-Pw-1234-abce", challenge="fake")
        self.challenge_calls.assert_called_once_with("fake")

    def test_five_failures_from_an_address_give_429_with_retry_after(self):
        for _ in range(admin_entry.IP_FAILURES):
            self.assertEqual(self.login(password="Wrong-Fake-Pw-1234-abcd").status_code, 401)
        blocked = self.login()                                                 # even the right password waits
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.headers["Retry-After"], str(admin_entry.WINDOW_SECONDS))
        self.assertEqual(blocked.json()["detail"]["code"], "rate_limited")

    def test_ten_failures_in_all_close_the_entry_for_everybody(self):
        for number in range(admin_entry.GLOBAL_FAILURES):
            with mock.patch.object(admin_entry.web_safety, "get_client_ip", return_value=f"203.0.113.{number}"):
                self.assertEqual(self.login(password="Wrong-Fake-Pw-1234-abcd").status_code, 401)
        with mock.patch.object(admin_entry.web_safety, "get_client_ip", return_value="198.51.100.7"):
            closed = self.login()
        self.assertEqual((closed.status_code, closed.headers["Retry-After"]), (429, str(admin_entry.LOCK_SECONDS)))
        self.assertTrue(admin_entry.is_locked())

    def test_without_a_password_nothing_gets_in(self):
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM admin_credentials")
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(self.login().status_code, 401)

    def test_unknown_fields_and_huge_values_are_refused(self):
        self.assertEqual(self.client.post("/admin-entry/login", json={"segment": FAKE_PATH, "password": "x", "email": "a@b.c"}).status_code, 422)
        self.assertEqual(self.client.post("/admin-entry/login", json={"segment": FAKE_PATH, "password": "x" * 5000}).status_code, 422)

    # ----- the password rules and the bootstrap
    def test_the_password_rules(self):
        self.assertEqual(admin_entry.policy_problem("Short-1"), "too_short")
        self.assertEqual(admin_entry.policy_problem("x" * 200), "too_long")
        self.assertEqual(admin_entry.policy_problem("passwordpassword1"), "too_common")
        self.assertEqual(admin_entry.policy_problem("aaaaaaaaaaaaaaaaaaa"), "too_common")
        self.assertEqual(admin_entry.policy_problem("1234567890123456"), "too_common")
        self.assertEqual(admin_entry.policy_problem("Thundbalance2025!!", ""), "too_common")
        self.assertEqual(admin_entry.policy_problem("my-boss@test-admin-entry.example-x", ADMIN), "contains_email")
        self.assertEqual(admin_entry.policy_problem("Xq-boss-91-Lmnop-zt", ADMIN), "contains_email")
        self.assertIsNone(admin_entry.policy_problem(FAKE_PASSWORD, ADMIN))

    def test_the_bootstrap_sets_a_new_value_once_and_never_keeps_it_in_clear(self):
        first = "Fake-Bootstrap-Pw-5521-Rt"
        with mock.patch.dict(os.environ, {"ADMIN_BOOTSTRAP_PASSWORD": first}):
            self.assertEqual(admin_entry.bootstrap(ADMIN), "set")
            self.assertEqual(admin_entry.bootstrap(ADMIN), "unchanged")       # idempotent
        row = admin_entry._row()
        self.assertNotIn(first, " ".join(row))
        self.assertTrue(row[0].startswith("$argon2id$"))
        self.assertEqual(self.login(password=first).status_code, 200)
        with mock.patch.dict(os.environ, {"ADMIN_BOOTSTRAP_PASSWORD": "short"}):
            self.assertEqual(admin_entry.bootstrap(ADMIN), "refused")
        with mock.patch.dict(os.environ, {"ADMIN_BOOTSTRAP_PASSWORD": ""}):
            self.assertEqual(admin_entry.bootstrap(ADMIN), "absent")

    # ----- require_admin and the custom login
    def test_a_custom_login_is_the_administrator_only_for_the_administrator_uid_with_the_claim(self):
        base = {"iss": ISS, "email": ADMIN, "email_verified": True, "firebase": {"sign_in_provider": "custom"}}
        good = {**base, "sub": FAKE_UID, "user_id": FAKE_UID, admin_entry.CLAIM: "password"}
        cases = [(good, True), ({**good, "sub": "uid-other", "user_id": "uid-other"}, False), ({k: v for k, v in good.items() if k != admin_entry.CLAIM}, False)]
        for claims, allowed in cases:
            with mock.patch.object(main.id_token, "verify_firebase_token", return_value=dict(claims)), mock.patch.object(main, "_check_revocation"):
                self.assertEqual(main._authorization_is_admin("Bearer t"), allowed)
                if allowed:
                    self.assertEqual(main.require_admin("Bearer t")["sub"], FAKE_UID)
                else:
                    with self.assertRaises(main.HTTPException) as caught:
                        main.require_admin("Bearer t")
                    self.assertEqual(caught.exception.status_code, 403)
        unverified = {**good, "email_verified": False}                                    # the panel password is the proof: the e-mail need not be verified
        with mock.patch.object(main.id_token, "verify_firebase_token", return_value=dict(unverified)), mock.patch.object(main, "_check_revocation"):
            self.assertTrue(main._authorization_is_admin("Bearer t"))
            self.assertEqual(main.require_admin("Bearer t")["sub"], FAKE_UID)
        no_claim = {k: v for k, v in unverified.items() if k != admin_entry.CLAIM}
        with mock.patch.object(main.id_token, "verify_firebase_token", return_value=no_claim), mock.patch.object(main, "_check_revocation"):
            self.assertFalse(main._authorization_is_admin("Bearer t"))
        email_login = {"iss": ISS, "email": ADMIN, "email_verified": True, "sub": "uid-email-login", "firebase": {"sign_in_provider": "password"}}
        with mock.patch.object(main.id_token, "verify_firebase_token", return_value=email_login), mock.patch.object(main, "_check_revocation"):
            self.assertEqual(main.require_admin("Bearer t")["sub"], "uid-email-login")          # the usual login does not change

    # ----- the settings
    def test_changing_the_password_checks_the_current_one_the_rules_and_revokes_the_sessions(self):
        main.app.dependency_overrides[main.require_admin] = lambda: {"sub": FAKE_UID, "user_id": FAKE_UID, "email": ADMIN}
        try:
            with mock.patch.object(admin_entry.firebase_accounts, "revoke_logins") as revoke:
                new = "Fake-New-Panel-Pw-8810-Zz"
                wrong = self.client.post("/admin/settings/admin-password", json={"current": "Not-The-Fake-Pw-0000", "new": new, "repeat": new})
                self.assertEqual((wrong.status_code, wrong.json()["detail"]["code"]), (400, "wrong_current"))
                mismatch = self.client.post("/admin/settings/admin-password", json={"current": FAKE_PASSWORD, "new": new, "repeat": new + "x"})
                self.assertEqual(mismatch.json()["detail"]["code"], "mismatch")
                weak = self.client.post("/admin/settings/admin-password", json={"current": FAKE_PASSWORD, "new": "short", "repeat": "short"})
                self.assertEqual(weak.json()["detail"]["code"], "too_short")
                revoke.assert_not_called()
                done = self.client.post("/admin/settings/admin-password", json={"current": FAKE_PASSWORD, "new": new, "repeat": new})
                self.assertEqual(done.status_code, 200, done.text)
                revoke.assert_called_once_with(FAKE_UID)
            self.assertEqual(self.login(password=new).status_code, 200)
            admin_entry.reset_limits()
            self.assertEqual(self.login(password=FAKE_PASSWORD).status_code, 401)
            status = self.client.get("/admin/admin-entry").json()
            self.assertEqual((status["path_from_env"], status["has_password"]), (True, True))
            self.assertLessEqual(len(status["accesses"]), 20)
            self.assertGreaterEqual(status["failures_24h"], 0)
            self.assertNotIn(FAKE_PASSWORD, str(status))
            self.assertNotIn(FAKE_PATH, str(status))
            rotate = self.client.post("/admin/settings/admin-path/rotate")
            self.assertEqual((rotate.status_code, rotate.json()["detail"]["code"]), (409, "path_from_env"))
        finally:
            main.app.dependency_overrides.pop(main.require_admin, None)

    def test_nothing_secret_is_written_in_the_code(self):
        for name in ("admin_entry.py", "admin_access.py"):
            source = open(os.path.join(os.path.dirname(admin_entry.__file__), name), encoding="utf-8").read()
            self.assertIn('ADMIN_ENTRY_PATH"', source if name == "admin_access.py" else 'ADMIN_ENTRY_PATH"')
            self.assertNotRegex(source, r'os\.getenv\("ADMIN_BOOTSTRAP_PASSWORD",\s*"[^"]+"\)')      # no default value


if __name__ == "__main__":
    unittest.main()
