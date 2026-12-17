"""Tests for registration, authentication, CSRF, and account isolation."""

from datetime import date
import secrets
import unittest

from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app, db
from app.models import Budget, Transaction, User


class AuthenticationApiTests(unittest.TestCase):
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
        self.client = self.app.test_client()
        self.csrf_token = self.csrf()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def csrf(self, client=None):
        response = (client or self.client).get("/api/auth/csrf")
        self.assertEqual(response.status_code, 200)
        return response.json["csrf_token"]

    def headers(self, token=None):
        return {"X-CSRF-Token": token or self.csrf_token}

    def register(self, **overrides):
        payload = {"name": "Asha Rao", "email": "asha@example.com", "password": "correct-horse-1"}
        payload.update(overrides)
        return self.client.post(
            "/api/auth/register", json=payload, headers=self.headers()
        )

    def create_user(self, name="Asha Rao", email="asha@example.com", password="correct-horse-1"):
        user = User(
            name=name,
            email=email,
            password_hash=generate_password_hash(password),
        )
        db.session.add(user)
        db.session.commit()
        return user

    def sign_in_session(self, client, user):
        with client.session_transaction() as session:
            session["_user_id"] = str(user.id)
            session["_fresh"] = True

    def test_successful_registration_hashes_password_and_omits_hash(self):
        response = self.register()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["user"]["name"], "Asha Rao")
        self.assertEqual(response.json["user"]["email"], "asha@example.com")
        self.assertNotIn("password_hash", response.json["user"])
        user = User.query.filter_by(email="asha@example.com").one()
        self.assertNotEqual(user.password_hash, "correct-horse-1")
        self.assertTrue(check_password_hash(user.password_hash, "correct-horse-1"))
        self.assertEqual(self.client.get("/api/auth/profile").status_code, 200)
        self.assertTrue(response.json["csrf_token"])

    def test_duplicate_email_is_rejected_case_insensitively(self):
        first = self.register()
        self.assertEqual(first.status_code, 201)
        response = self.client.post(
            "/api/auth/register",
            json={"name": "Asha Rao", "email": "ASHA@EXAMPLE.COM", "password": "correct-horse-1"},
            headers=self.headers(first.json["csrf_token"]),
        )
        self.assertEqual(response.status_code, 409)
        self.assertIn("already exists", response.json["error"])
        self.assertEqual(User.query.count(), 1)

    def test_registration_validates_email_and_password(self):
        for payload in (
            {"email": "not-an-email"},
            {"password": "short"},
            {"name": " "},
        ):
            with self.subTest(payload=payload):
                response = self.register(**payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json)
        self.assertEqual(User.query.count(), 0)

    def test_successful_login_and_profile(self):
        self.create_user()
        response = self.client.post(
            "/api/auth/login",
            json={"email": "ASHA@example.com", "password": "correct-horse-1"},
            headers=self.headers(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["user"]["email"], "asha@example.com")
        profile = self.client.get("/api/auth/profile")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json["user"]["name"], "Asha Rao")
        self.assertNotIn("password_hash", profile.json["user"])

    def test_incorrect_password_returns_friendly_error(self):
        self.create_user()
        response = self.client.post(
            "/api/auth/login",
            json={"email": "asha@example.com", "password": "wrong-password"},
            headers=self.headers(),
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json["error"], "email or password is incorrect")

    def test_logout_ends_session(self):
        user = self.create_user()
        self.sign_in_session(self.client, user)
        token = self.csrf()
        response = self.client.post("/api/auth/logout", headers=self.headers(token))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/profile").status_code, 401)

    def test_unauthorized_access_and_csrf_rejection(self):
        for endpoint in ("/api/auth/profile", "/api/transactions", "/api/budgets"):
            self.assertEqual(self.client.get(endpoint).status_code, 401)
        missing_token = self.client.post("/api/auth/register", json={})
        self.assertEqual(missing_token.status_code, 400)
        self.assertIn("CSRF", missing_token.json["error"])
        with_token = self.client.post(
            "/api/transactions", json={}, headers=self.headers()
        )
        self.assertEqual(with_token.status_code, 401)

    def test_user_data_isolation_in_transactions_and_budgets(self):
        owner = self.create_user("Asha Rao", "asha@example.com")
        another = self.create_user("Dev Shah", "dev@example.com", "another-password-1")
        owner_tx = Transaction(
            user_id=owner.id, amount="10.00", transaction_type="expense",
            category="Food", description="", date=date(2026, 12, 1),
        )
        another_tx = Transaction(
            user_id=another.id, amount="90.00", transaction_type="expense",
            category="Travel", description="", date=date(2026, 12, 1),
        )
        owner_budget = Budget(
            user_id=owner.id, category="Food", monthly_limit="100.00", month="2026-12"
        )
        another_budget = Budget(
            user_id=another.id, category="Travel", monthly_limit="900.00", month="2026-12"
        )
        db.session.add_all([owner_tx, another_tx, owner_budget, another_budget])
        db.session.commit()

        self.sign_in_session(self.client, owner)
        self.csrf_token = self.csrf()
        tx_list = self.client.get("/api/transactions").json["transactions"]
        budget_list = self.client.get("/api/budgets").json["budgets"]
        self.assertEqual([row["id"] for row in tx_list], [owner_tx.id])
        self.assertEqual([row["id"] for row in budget_list], [owner_budget.id])
        self.assertEqual(self.client.get(f"/api/transactions/{another_tx.id}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/budgets/{another_budget.id}").status_code, 404)

        create_budget = self.client.post(
            "/api/budgets",
            json={"category": "Bills", "monthly_limit": "250.00", "month": "2026-12"},
            headers=self.headers(),
        )
        self.assertEqual(create_budget.status_code, 201)
        self.assertEqual(create_budget.json["budget"]["user_id"], owner.id)

    def test_full_auth_persistence_and_finance_lifecycle(self):
        # Register a new account and verify session persists across requests.
        register = self.register(
            name="Meera Nair",
            email="meera@example.com",
            password="secure-password-42",
        )
        self.assertEqual(register.status_code, 201)
        token = register.json["csrf_token"]

        profile = self.client.get("/api/auth/profile")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json["user"]["email"], "meera@example.com")

        # Create transaction and budget under the registered session.
        tx = self.client.post(
            "/api/transactions",
            json={
                "amount": "450.00",
                "transaction_type": "expense",
                "category": "Groceries",
                "description": "Weekly groceries",
                "date": "2026-12-10",
            },
            headers=self.headers(token),
        )
        self.assertEqual(tx.status_code, 201)

        budget = self.client.post(
            "/api/budgets",
            json={"category": "Groceries", "monthly_limit": "1000.00", "month": "2026-12"},
            headers=self.headers(token),
        )
        self.assertEqual(budget.status_code, 201)

        # Logout invalidates session, then login restores access to user's data.
        logout = self.client.post("/api/auth/logout", headers=self.headers(token))
        self.assertEqual(logout.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/profile").status_code, 401)

        fresh_csrf = self.csrf()
        login = self.client.post(
            "/api/auth/login",
            json={"email": "meera@example.com", "password": "secure-password-42"},
            headers=self.headers(fresh_csrf),
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        budgets_res = self.client.get("/api/budgets?month=2026-12")
        self.assertEqual(budgets_res.status_code, 200)
        self.assertEqual(budgets_res.json["budgets"][0]["used_amount"], "450.00")


if __name__ == "__main__":
    unittest.main()
