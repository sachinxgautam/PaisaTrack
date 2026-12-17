"""Regression tests for month-aware expense budget calculations."""

import secrets
import unittest
from datetime import date
from decimal import Decimal

from app import create_app, db
from app.models import Budget, Transaction, User
from app.routes import _budget_usage_json


class BudgetUsageTests(unittest.TestCase):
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
        self.user = User(name="Budget Tester", email="budget@example.test", password_hash="unused")
        db.session.add(self.user)
        db.session.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session["_user_id"] = str(self.user.id)
            session["_fresh"] = True
        self.csrf = self.client.get("/api/auth/csrf").json["csrf_token"]

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def add_transaction(self, amount, kind, category, transaction_date):
        transaction = Transaction(
            user_id=self.user.id,
            amount=amount,
            transaction_type=kind,
            category=category,
            description="budget regression fixture",
            date=transaction_date,
        )
        db.session.add(transaction)
        db.session.commit()
        return transaction

    def usage(self, month="2026-12"):
        response = self.client.get(f"/api/budgets?month={month}")
        self.assertEqual(response.status_code, 200)
        return {item["category"].lower(): item for item in response.json["budgets"]}

    def test_overall_budget_tracks_only_expenses_and_recomputes_after_crud(self):
        overall = Budget(
            user_id=self.user.id,
            category="Overall",
            monthly_limit="10000.00",
            month="2026-12",
        )
        food_budget = Budget(
            user_id=self.user.id,
            category="food",
            monthly_limit="2500.00",
            month="2026-12",
        )
        db.session.add_all([overall, food_budget])
        db.session.commit()

        food = self.add_transaction("1200.00", "expense", "Food", date(2026, 12, 3))
        travel = self.add_transaction("2000.00", "expense", "Travel", date(2026, 12, 9))
        self.add_transaction("8000.00", "income", "Salary", date(2026, 12, 1))
        # Same category but a different year/month must not affect this budget.
        self.add_transaction("500.00", "expense", "Food", date(2025, 12, 12))
        self.add_transaction("700.00", "expense", "Food", date(2027, 1, 2))

        result = self.usage()
        self.assertEqual(result["overall"]["used_amount"], "3200.00")
        self.assertEqual(result["overall"]["remaining_amount"], "6800.00")
        self.assertEqual(result["overall"]["usage_percentage"], "32.00")
        self.assertEqual(result["overall"]["budget_scope"], "overall")
        self.assertEqual(result["food"]["used_amount"], "1200.00")
        self.assertEqual(result["food"]["remaining_amount"], "1300.00")
        self.assertEqual(result["food"]["usage_percentage"], "48.00")
        self.assertEqual(result["food"]["budget_scope"], "category")

        response = self.client.patch(
            f"/api/transactions/{food.id}",
            json={"amount": "1500.00"},
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(response.status_code, 200)
        result = self.usage()
        self.assertEqual(result["overall"]["used_amount"], "3500.00")
        self.assertEqual(result["overall"]["remaining_amount"], "6500.00")
        self.assertEqual(result["overall"]["usage_percentage"], "35.00")
        self.assertEqual(result["food"]["used_amount"], "1500.00")

        response = self.client.delete(
            f"/api/transactions/{travel.id}",
            headers={"X-CSRF-Token": self.csrf},
        )
        self.assertEqual(response.status_code, 204)
        result = self.usage()
        self.assertEqual(result["overall"]["used_amount"], "1500.00")
        self.assertEqual(result["overall"]["remaining_amount"], "8500.00")
        self.assertEqual(result["overall"]["usage_percentage"], "15.00")

    def test_over_budget_amounts_are_not_clamped_and_zero_limit_never_divides(self):
        budget = Budget(
            user_id=self.user.id,
            category="Overall",
            monthly_limit="1000.00",
            month="2026-12",
        )
        db.session.add(budget)
        db.session.commit()
        self.add_transaction("1250.00", "expense", "Housing", date(2026, 12, 2))

        result = self.usage()["overall"]
        self.assertEqual(result["used_amount"], "1250.00")
        self.assertEqual(result["remaining_amount"], "-250.00")
        self.assertEqual(result["usage_percentage"], "125.00")

        zero_limit_budget = Budget(
            user_id=self.user.id,
            category="Overall",
            monthly_limit=Decimal("0.00"),
            month="2026-11",
        )
        payload = _budget_usage_json(zero_limit_budget, {}, Decimal("25.00"))
        self.assertEqual(payload["remaining_amount"], "-25.00")
        self.assertEqual(payload["usage_percentage"], "100.00")

    def test_empty_or_invalid_month_does_not_mix_other_years(self):
        db.session.add(Budget(
            user_id=self.user.id,
            category="Overall",
            monthly_limit="10000.00",
            month="2026-12",
        ))
        db.session.commit()
        self.add_transaction("900.00", "expense", "Food", date(2025, 12, 1))
        self.assertEqual(self.usage("2026-12")["overall"]["used_amount"], "0.00")
        invalid = self.client.get("/api/budgets?month=2026-13")
        self.assertEqual(invalid.status_code, 400)


if __name__ == "__main__":
    unittest.main()
