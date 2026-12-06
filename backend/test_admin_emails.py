"""More than one administrator (backend/admin_emails.py, docs/ADMIN_ACCESS.md). Every address here is FAKE.

    python -m unittest test_admin_emails -v
"""
import os
import unittest
from unittest import mock

import admin_emails
import client_lifecycle
import main

MAIN = "boss@test-admin-emails.example"
MORE = "second@test-admin-emails.example"
THIRD = "Third@Test-Admin-Emails.example"
ISS = f"https://securetoken.google.com/{main.FIREBASE_PROJECT_ID}"


def claims(email, verified=True, provider="password"):
    return {"iss": ISS, "email": email, "email_verified": verified, "sub": f"uid-{email}", "firebase": {"sign_in_provider": provider}}


class MoreAdministrators(unittest.TestCase):
    def setUp(self):
        self.patches = [mock.patch.object(main, "ADMIN_EMAIL", MAIN), mock.patch.dict(os.environ, {"ADMIN_EMAILS": f" {MORE} , {THIRD};{MAIN}"})]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()

    def test_the_group_has_the_main_address_first_without_repeats_and_in_lower_case(self):
        self.assertEqual(admin_emails.parse(main._admin_group()), [MAIN, MORE, THIRD.casefold()])
        self.assertEqual(admin_emails.primary(main._admin_group()), MAIN)
        self.assertTrue(admin_emails.contains(main._admin_group(), "SECOND@test-admin-emails.example"))
        self.assertFalse(admin_emails.contains(main._admin_group(), "someone@test-admin-emails.example"))
        self.assertFalse(admin_emails.contains(main._admin_group(), ""))

    def test_without_the_main_address_nobody_is_an_administrator_even_with_the_list(self):
        with mock.patch.object(main, "ADMIN_EMAIL", ""):
            self.assertEqual(main._admin_group(), "")
            self.assertFalse(main.is_admin_address(MORE))

    def test_the_extra_administrators_pass_require_admin_and_a_stranger_does_not(self):
        for email in (MAIN, MORE, THIRD):
            with mock.patch.object(main.id_token, "verify_firebase_token", return_value=claims(email)), mock.patch.object(main, "_check_revocation"):
                self.assertEqual(main.require_admin("Bearer t")["email"], email)
                self.assertTrue(main._authorization_is_admin("Bearer t"))
        with mock.patch.object(main.id_token, "verify_firebase_token", return_value=claims("stranger@test-admin-emails.example")), mock.patch.object(main, "_check_revocation"):
            with self.assertRaises(main.HTTPException) as caught:
                main.require_admin("Bearer t")
            self.assertEqual(caught.exception.status_code, 403)
            self.assertFalse(main._authorization_is_admin("Bearer t"))

    def test_an_extra_administrator_still_needs_a_verified_e_mail(self):
        with mock.patch.object(main.id_token, "verify_firebase_token", return_value=claims(MORE, verified=False)), mock.patch.object(main, "_check_revocation"):
            with self.assertRaises(main.HTTPException) as caught:
                main.require_admin("Bearer t")
            self.assertEqual(caught.exception.detail["code"], "email_not_verified")

    def test_the_panel_password_session_is_only_for_the_main_administrator(self):
        custom = {**claims(MORE, provider="custom"), "tb_entry": "password"}
        with mock.patch.object(main.id_token, "verify_firebase_token", return_value=custom), mock.patch.object(main, "_check_revocation"), \
                mock.patch.object(main.admin_entry, "admin_uid", return_value="uid-someone-else"):
            self.assertFalse(main._authorization_is_admin("Bearer t"))

    def test_no_administrator_account_can_be_deleted(self):
        group = main._admin_group()
        for email in (MAIN, MORE, THIRD):
            with self.assertRaises(main.HTTPException) as caught:
                client_lifecycle._refuse_protected(email, None, {"email": "x@test-admin-emails.example"}, group)
            self.assertEqual(caught.exception.status_code, 403)
        client_lifecycle._refuse_protected("client@test-admin-emails.example", None, {"email": "x@test-admin-emails.example"}, group)

    def test_no_address_is_written_in_the_code(self):
        source = open(admin_emails.__file__, encoding="utf-8").read()
        self.assertNotRegex(source, r"[\w.]+@[\w.-]+\.(com|es|org|net)")
        self.assertIn('"ADMIN_EMAILS"', source)


if __name__ == "__main__":
    unittest.main()
