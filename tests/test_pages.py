"""Smoke tests for the authenticated HTML application pages."""

import secrets
import unittest
from unittest.mock import patch

from app import create_app, db
from app.models import User
from sqlalchemy.exc import SQLAlchemyError


class FrontendPageTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "SECRET_KEY": secrets.token_hex(32),
            }
        )
        self.context = self.app.app_context()
        self.context.push()
        db.drop_all()
        db.create_all()
        self.user = User(name="Page Tester", email="pages@example.test", password_hash="unused")
        db.session.add(self.user)
        db.session.commit()
        self.client = self.app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def test_public_auth_pages_and_protected_page_redirect(self):
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertEqual(self.client.get("/register").status_code, 200)
        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/login"))
        self.assertEqual(self.client.get("/api/transactions").status_code, 401)

    def test_health_endpoint_checks_database(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json,
            {"status": "ok", "application": "PaisaTrack", "database": "ok"},
        )

    def test_health_endpoint_hides_database_error_details(self):
        with patch(
            "app.routes.db.session.execute",
            side_effect=SQLAlchemyError("private connection detail"),
        ):
            response = self.client.get("/health")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json,
            {
                "status": "error",
                "application": "PaisaTrack",
                "database": "unavailable",
            },
        )
        self.assertNotIn(b"private connection detail", response.data)

    def test_all_workspace_pages_render_for_signed_in_user(self):
        with self.client.session_transaction() as session:
            session["_user_id"] = str(self.user.id)
            session["_fresh"] = True
        for path in ("/dashboard", "/transactions", "/budgets", "/analytics", "/settings"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(b"PaisaTrack", response.data)

    def test_frontend_assets_are_served(self):
        css = self.client.get("/static/css/app.css")
        javascript = self.client.get("/static/js/app.js")
        self.assertEqual(css.status_code, 200)
        self.assertIn(b"--violet", css.data)
        self.assertEqual(javascript.status_code, 200)
        self.assertIn(b"X-CSRF-Token", javascript.data)
        css.close()
        javascript.close()


if __name__ == "__main__":
    unittest.main()
