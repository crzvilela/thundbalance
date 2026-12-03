"""The outer walls of the API (api_models.py, api_guard.py, require_admin):

    python -m unittest test_api_hardening -v

Unknown or oversized fields 422; bodies over 1 MB 413 (also in chunks) while uploads keep their own limits; the clients' writes and the
availability routes limited in the database (it survives a restart); one error shape; the administrator needs ADMIN_EMAIL and a verified
e-mail; and what the site really sends is still accepted.
"""
import base64
import json
import unittest
from datetime import date, timedelta
from unittest import mock

import testsafety
from fastapi.testclient import TestClient

import api_guard
import api_models
import main
import trainer_choice
import web_safety
from database import get_connection


def token_for(sub):
    """A token-shaped text naming an account (only counted by the limiter: never accepted by any route)."""
    part = base64.urlsafe_b64encode(json.dumps({"sub": sub}).encode()).decode().rstrip("=")
    return f"Bearer x.{part}.y"


class Hardening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        testsafety.require_local_database()
        web_safety.ensure_rate_limit_table()
        cls.http = TestClient(main.app, raise_server_exceptions=False)

    def setUp(self):
        main.app.dependency_overrides.clear()
        self.addCleanup(main.app.dependency_overrides.clear)
        for limiter in (api_guard.user_limit, api_guard.ip_limit, api_guard.inbox_limit, trainer_choice._limit):
            limiter.clear()
        main._trial_hits.clear()

    # ----- strict models
    def test_an_unknown_field_or_a_text_over_its_limit_is_a_422_on_the_public_forms(self):
        base = {"name": "Ana Ruiz", "email": "ana@test-hardening.example", "message": "Hola, una pregunta.", "privacy_consent": True, "consent_version": "v1"}
        for body, field in (({**base, "is_admin": True}, "is_admin"), ({**base, "name": "x" * 121}, "name"),
                            ({**base, "email": "a" * 250 + "@x.es"}, "email"), ({**base, "message": "x" * 3001}, "message")):
            answer = self.http.post("/contact-messages", json=body)
            self.assertEqual(answer.status_code, 422, field)
            detail = answer.json()["detail"]
            self.assertEqual(detail["code"], "validation_error")
            self.assertEqual(detail["fields"][0]["loc"][-1], field)
            self.assertNotIn("x" * 50, answer.text)                                 # the value sent is never repeated
        trial = {"full_name": "Ana", "email": "a@b.es", "phone": "600123456", "experience": "Beginner", "session_date": "2030-01-07",
                 "session_time": "10:00", "privacy_consent": True, "consent_version": "v1", "price": 0}
        self.assertEqual(self.http.post("/trial-sessions", json=trial).status_code, 422)
        self.assertEqual(self.http.post("/trial-sessions", json={**trial, "price": None, "age": -5}).status_code, 422)

    def test_every_request_model_is_strict_and_caps_its_texts(self):
        from fastapi.routing import APIRoute
        from pydantic import BaseModel
        models = set()
        for route in main.app.routes:
            if isinstance(route, APIRoute):
                for param in route.dependant.body_params:
                    annotation = param.field_info.annotation
                    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
                        models.add(annotation)
        self.assertGreaterEqual(len(models), 40)
        for model in models:
            self.assertEqual(model.model_config.get("extra"), "forbid", model.__name__)
            self.assertLessEqual(model.model_config.get("str_max_length") or 10 ** 9, 40000, model.__name__)

    def test_what_the_site_really_sends_is_still_accepted(self):
        schedule = [{"weekday": "Monday", "time": "10:00", "trainer_id": None}]
        samples = {                                           # the bodies the frontend builds today (src/), field by field
            main.TrialSessionCreate: {"challenge": "c", "tb_hp": "", "lang": "es", "full_name": "Ana Ruiz", "email": "a@b.es", "phone": "+34600111222",
                                      "birth_date": None, "goals": ["Lose weight"], "privacy_consent": True, "consent_version": "2026-11-15",
                                      "experience": "Beginner", "session_date": "2030-01-07", "session_time": "10:00", "session_type": "dual",
                                      "second_person_name": "Bea", "second_person_email": "b@c.es"},
            main.ClientRequestCreate: {"pack_id": 1, "privacy_consent": True, "consent_version": "2026-11-15", "sessions_per_week": 1,
                                       "schedule": schedule, "session_type": "individual"},
            main.UserCreate: {"challenge": "c", "firebase_uid": "uid", "nome": "Ana", "email": "a@b.es", "foto": None, "telefone": "+34600111222",
                              "codigo_pais": "+34", "cidade": "Barcelona", "morada": "Calle 1", "cep": "08005", "privacy_consent": True, "consent_version": "v"},
            main.UpdateProfile: {"telefone": "+34600111222", "cidade": "Barcelona", "cep": "08005", "morada": "Calle 1", "codigo_pais": "+34",
                                 "tax_id_type": "DNI", "tax_id": "12345678Z"},
            main.ApproveRequest: {"extra_recipients": [], "share_calendar": True, "request_id": 1, "schedule": schedule, "start_date": "2030-01-07",
                                  "allow_conflicts": False, "allow_overlaps": False, "pack_id": 1, "sessions_per_week": 1},
            main.NewPack: {"extra_recipients": ["x@y.es"], "share_calendar": True, "pack_id": 1, "sessions_per_week": 1, "schedule": schedule,
                           "start_date": "2030-01-07", "session_type": "individual", "allow_conflicts": False, "allow_overlaps": False},
            main.PackPreview: {"client_id": None, "pack_id": 1, "sessions_per_week": 1, "schedule": schedule, "start_date": "2030-01-07", "session_type": "individual"},
            main.TrainingVideoCreate: {"title": "T", "description": "D", "video_source": "upload", "video_url": "/uploads/a.mp4"},
        }
        for model, body in samples.items():
            model.model_validate(body)                        # raises if the site's own body were refused

    # ----- body size
    def test_a_json_body_over_1_mb_is_413_with_or_without_content_length_and_uploads_keep_their_own_limit(self):
        big = json.dumps({"name": "x" * (2 * 1024 * 1024)})
        answer = self.http.post("/contact-messages", content=big, headers={"Content-Type": "application/json"})
        self.assertEqual((answer.status_code, answer.json()["detail"]["code"]), (413, "payload_too_large"))

        def chunks():
            for _ in range(3):
                yield b'{"name": "' + b"x" * (700 * 1024)
            yield b'"}'
        chunked = self.http.post("/contact-messages", content=chunks(), headers={"Content-Type": "application/json"})
        self.assertEqual(chunked.status_code, 413)
        self.assertEqual(self.http.post("/contact-messages", json={"x": "small"}).status_code, 422)             # small: reaches the route
        upload = self.http.post("/landing-page/upload-image", files={"file": ("a.jpg", b"\xff\xd8\xff" + b"0" * (3 * 1024 * 1024), "image/jpeg")})
        self.assertNotEqual(upload.status_code, 413)                                     # 3 MB image: not the 1 MB wall (401: not signed in)

    # ----- the clients' writes and the availability
    def test_the_clients_writes_are_limited_per_account_with_429_and_retry_after(self):
        with mock.patch.object(api_guard.user_limit, "limit", 3), mock.patch.object(api_guard.user_limit._memory, "limit", 3):
            codes = [self.http.put("/me/language", json={"lang": "es"}, headers={"Authorization": token_for("uid-hard-1")}).status_code for _ in range(5)]
            self.assertNotIn(429, codes[:3])
            self.assertEqual(codes[3:], [429, 429])
            other = self.http.put("/me/language", json={"lang": "es"}, headers={"Authorization": token_for("uid-hard-2")})
            self.assertNotEqual(other.status_code, 429)                                   # another account is not affected
        last = self.http.put("/me/language", json={"lang": "es"}, headers={"Authorization": token_for("uid-hard-1")})
        self.assertNotEqual(last.status_code, 429)                                        # with the normal limit it goes through again

    def test_every_client_write_route_is_covered(self):
        for path in ("/client-requests", "/me/sessions/12/reschedule-request", "/users", "/profile/3", "/profile/3/photo", "/me/deletion-request",
                     "/me/language", "/me/reschedule-requests/4/accept", "/me/calendar-feed/regenerate", "/me/password-changed"):
            self.assertTrue(api_guard.CLIENT_WRITES.fullmatch(path), path)
        self.assertTrue(api_guard.INBOX_WRITES.fullmatch("/inbox/7/read"))
        for path in ("/admin/clients", "/trial-sessions", "/contact-messages"):         # these have their own limits (or are the admin's)
            self.assertFalse(api_guard.CLIENT_WRITES.fullmatch(path), path)

    def test_the_rate_limit_rows_survive_a_restart_of_the_server(self):
        with mock.patch.object(api_guard.ip_limit, "limit", 2), mock.patch.object(api_guard.ip_limit._memory, "limit", 2):
            for _ in range(2):
                self.http.put("/me/language", json={"lang": "es"})
            api_guard.ip_limit._memory.hits.clear()                                        # what a restart forgets
            self.assertEqual(self.http.put("/me/language", json={"lang": "es"}).status_code, 429)
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM rate_limit_hits WHERE bucket = 'client_write_ip'")
        self.assertGreaterEqual(cur.fetchone()[0], 2)
        conn.close()

    def test_the_availability_routes_use_the_shared_limiter(self):
        self.assertIsInstance(trainer_choice._limit, web_safety.SharedRateLimit)
        day = date.today() + timedelta(days=10)
        while day.weekday() > 4:
            day += timedelta(days=1)
        with mock.patch.object(trainer_choice, "RATE_LIMIT", 2):
            codes = [self.http.get(f"/available-trainers?date={day}&time=10:00").status_code for _ in range(3)]
        self.assertEqual(codes[-1], 429)

    # ----- one error shape
    def test_every_family_of_routes_answers_errors_in_the_same_shape(self):
        samples = [self.http.get("/no-such-route"), self.http.post("/contact-messages", json={}),
                   self.http.get("/me/roles"), self.http.post("/client-requests", json={}), self.http.put("/admin/legal/settings", json={})]
        for answer in samples:
            detail = answer.json()["detail"]
            self.assertIsInstance(detail, dict, answer.request.url)
            self.assertTrue(detail["code"] and isinstance(detail["message"], str), answer.text)
        self.assertEqual(api_guard.common_shape(409, "Busy"), {"code": "conflict", "message": "Busy"})
        self.assertEqual(api_guard.common_shape(404, "Client not found")["code"], "missing")      # never "not_found" (an expired login for the panel)
        self.assertEqual(api_guard.common_shape(400, {"code": "x", "message": "y", "field": "f"}), {"code": "x", "message": "y", "field": "f"})

    # ----- the administrator
    def test_without_admin_email_nobody_is_the_administrator_and_the_email_must_be_verified(self):
        claims = {"iss": f"https://securetoken.google.com/{main.FIREBASE_PROJECT_ID}", "email": "boss@test-hardening.example", "email_verified": True}
        with mock.patch.object(main.id_token, "verify_firebase_token", return_value=dict(claims)), mock.patch.object(main, "_check_revocation"):
            with mock.patch.object(main, "ADMIN_EMAIL", ""):
                with self.assertRaises(main.HTTPException) as caught:
                    main.require_admin("Bearer t")
                self.assertEqual(caught.exception.status_code, 403)
                self.assertFalse(main._authorization_is_admin("Bearer t"))
            with mock.patch.object(main, "ADMIN_EMAIL", "boss@test-hardening.example"):
                self.assertEqual(main.require_admin("Bearer t")["email"], "boss@test-hardening.example")
                self.assertTrue(main._authorization_is_admin("Bearer t"))
        unverified = {**claims, "email_verified": False}
        with mock.patch.object(main.id_token, "verify_firebase_token", return_value=unverified), mock.patch.object(main, "_check_revocation"), \
                mock.patch.object(main, "ADMIN_EMAIL", "boss@test-hardening.example"):
            with self.assertRaises(main.HTTPException) as caught:
                main.require_admin("Bearer t")
            self.assertEqual((caught.exception.status_code, caught.exception.detail["code"]), (403, "email_not_verified"))
            self.assertFalse(main._authorization_is_admin("Bearer t"))
        google = {**unverified, "firebase": {"sign_in_provider": "google.com"}}            # Google only gives verified addresses
        with mock.patch.object(main.id_token, "verify_firebase_token", return_value=google), mock.patch.object(main, "_check_revocation"), \
                mock.patch.object(main, "ADMIN_EMAIL", "boss@test-hardening.example"):
            self.assertEqual(main.require_admin("Bearer t")["email"], "boss@test-hardening.example")

    def test_no_administrator_address_is_written_in_the_code(self):
        source = open(main.__file__, encoding="utf-8").read()
        self.assertNotIn("david@admin.es", source)
        self.assertIn('os.getenv("ADMIN_EMAIL", "")', source)

    def test_the_limits_of_the_text_types(self):
        self.assertEqual(api_models.In.model_config["extra"], "forbid")
        self.assertEqual(api_models.TEXT_MAX, 2000)


if __name__ == "__main__":
    unittest.main()
