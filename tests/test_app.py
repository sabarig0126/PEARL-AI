import base64
import re
import unittest

import app as pearl_app
from models import db


class PearlAppTests(unittest.TestCase):
    def setUp(self):
        pearl_app.app.config.update(
            TESTING=True,
            WTF_CSRF_ENABLED=False,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SECRET_KEY="test-secret-key-only",
        )
        with pearl_app.app.app_context():
            db.drop_all()
            db.create_all()
        self.client = pearl_app.app.test_client()

    def tearDown(self):
        with pearl_app.app.app_context():
            db.session.remove()
            db.drop_all()

    def test_security_headers_are_present(self):
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("csrf_token", response.get_data(as_text=True))

    def test_missing_csrf_is_rejected(self):
        response = self.client.post("/login", data={"login_id": "nobody", "password": "bad"})
        self.assertEqual(response.status_code, 400)

    def test_pdf_html_payload_gets_clear_error(self):
        html = b"<!doctype html><html><title>Cookie check</title></html>"
        payload = "data:application/pdf;base64," + base64.b64encode(html).decode("ascii")
        with self.assertRaisesRegex(ValueError, "webpage, not a PDF"):
            pearl_app.extract_pdf_text(payload, "not-really-a-pdf.pdf")

    def test_non_pdf_signature_is_rejected(self):
        content = b"This is not a PDF document"
        payload = "data:application/pdf;base64," + base64.b64encode(content).decode("ascii")
        with self.assertRaisesRegex(ValueError, "not a genuine PDF"):
            pearl_app.extract_pdf_text(payload, "fake.pdf")

    def test_password_policy(self):
        self.assertTrue(pearl_app.valid_password("PearlAI#2026"))
        self.assertFalse(pearl_app.valid_password("password"))

    def test_register_login_and_post_logout_flow(self):
        register_page = self.client.get("/register")
        token_match = re.search(
            r'name="csrf_token" value="([^"]+)"',
            register_page.get_data(as_text=True)
        )
        self.assertIsNotNone(token_match)
        token = token_match.group(1)

        response = self.client.post("/register", data={
            "csrf_token": token,
            "name": "Test User",
            "email": "pearl.audit.test@gmail.com",
            "birthday": "2000-01-01",
            "password": "PearlAI#2026",
            "confirm_password": "PearlAI#2026",
        })
        self.assertEqual(response.status_code, 302)

        login_page = self.client.get("/login")
        token_match = re.search(
            r'name="csrf_token" value="([^"]+)"',
            login_page.get_data(as_text=True)
        )
        self.assertIsNotNone(token_match)
        token = token_match.group(1)
        response = self.client.post("/login", data={
            "csrf_token": token,
            "login_id": "pearl.audit.test@gmail.com",
            "password": "PearlAI#2026",
        })
        self.assertEqual(response.status_code, 302)

        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        token_match = re.search(
            r'<meta name="csrf-token" content="([^"]+)"',
            home.get_data(as_text=True)
        )
        self.assertIsNotNone(token_match)
        response = self.client.post("/logout", data={"csrf_token": token_match.group(1)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 302)


if __name__ == "__main__":
    unittest.main()
