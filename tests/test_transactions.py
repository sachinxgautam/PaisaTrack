"""Tests for transaction CRUD, validation, ownership, and summaries."""

import secrets
import unittest
from datetime import date

from app import create_app, db
from app.models import Transaction, User


class TransactionApiTests(unittest.TestCase):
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
        self.user = User(name="Owner", email="owner@example.com", password_hash="test-hash")
        self.other_user = User(name="Other", email="other@example.com", password_hash="test-hash")
        db.session.add_all([self.user, self.other_user])
        db.session.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session["_user_id"] = str(self.user.id)
            session["_fresh"] = True
        self.csrf_token = self.client.get("/api/auth/csrf").json["csrf_token"]

    @property
    def csrf_headers(self):
        return {"X-CSRF-Token": self.csrf_token}

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def post_transaction(self, **overrides):
        payload = {
            "amount": "25.50",
            "transaction_type": "expense",
            "category": "Food",
            "description": "Lunch",
            "date": "2026-12-12",
        }
        payload.update(overrides)
        return self.client.post("/api/transactions", json=payload, headers=self.csrf_headers)

    def test_create_list_update_and_delete_transaction(self):
        response = self.post_transaction()
        self.assertEqual(response.status_code, 201)
        created = response.json["transaction"]
        self.assertEqual(created["user_id"], self.user.id)
        self.assertEqual(created["amount"], "25.50")

        listed = self.client.get("/api/transactions?month=2026-12")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json["transactions"]), 1)

        updated = self.client.patch(
            f"/api/transactions/{created['id']}",
            json={"amount": "30.00", "transaction_type": "income"},
            headers=self.csrf_headers,
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json["transaction"]["amount"], "30.00")
        self.assertEqual(updated.json["transaction"]["transaction_type"], "income")

        deleted = self.client.delete(f"/api/transactions/{created['id']}", headers=self.csrf_headers)
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get("/api/transactions").json["transactions"], [])

    def test_rejects_invalid_amount_type_date_and_owner_override(self):
        cases = [
            {"amount": "0"},
            {"amount": "-1"},
            {"amount": "1.239"},
            {"transaction_type": "transfer"},
            {"date": "12/12/2026"},
            {"user_id": self.other_user.id},
        ]
        for invalid in cases:
            with self.subTest(payload=invalid):
                response = self.post_transaction(**invalid)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json)
        self.assertEqual(Transaction.query.count(), 0)

    def test_user_cannot_read_or_change_another_users_transaction(self):
        transaction = Transaction(
            user_id=self.other_user.id,
            amount="80.00",
            transaction_type="expense",
            category="Travel",
            description="",
            date=date(2026, 12, 1),
        )
        db.session.add(transaction)
        db.session.commit()

        detail = self.client.get(f"/api/transactions/{transaction.id}")
        update = self.client.patch(
            f"/api/transactions/{transaction.id}",
            json={"amount": "1.00"},
            headers=self.csrf_headers,
        )
        delete = self.client.delete(
            f"/api/transactions/{transaction.id}", headers=self.csrf_headers
        )
        self.assertEqual(detail.status_code, 404)
        self.assertEqual(update.status_code, 404)
        self.assertEqual(delete.status_code, 404)
        self.assertEqual(self.client.get("/api/transactions").json["transactions"], [])

    def test_monthly_and_category_summaries_only_include_owner_and_month(self):
        entries = [
            ("1000.00", "income", "Salary", "2026-12-01", self.user.id),
            ("250.00", "expense", "Food", "2026-12-12", self.user.id),
            ("50.00", "expense", "Food", "2026-12-20", self.user.id),
            ("30.00", "expense", "Travel", "2026-11-30", self.user.id),
            ("9000.00", "income", "Other", "2026-12-10", self.other_user.id),
        ]
        for amount, kind, category, date_text, owner_id in entries:
            transaction = Transaction(
                user_id=owner_id,
                amount=amount,
                transaction_type=kind,
                category=category,
                date=date.fromisoformat(date_text),
            )
            db.session.add(transaction)
        db.session.commit()

        summary = self.client.get("/api/summary/monthly?month=2026-12")
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json, {
            "month": "2026-12", "income": "1000.00", "expense": "300.00", "net": "700.00"
        })

        categories = self.client.get("/api/summary/categories?month=2026-12")
        self.assertEqual(categories.status_code, 200)
        self.assertEqual(categories.json["categories"], [{"category": "Food", "amount": "300.00"}])

    def test_api_requires_login(self):
        with self.client.session_transaction() as session:
            session.clear()
        response = self.client.get("/api/transactions")
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
