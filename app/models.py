"""Database models for PaisaTrack."""

from datetime import date

from flask_login import UserMixin

from app import db


class User(UserMixin, db.Model):
    """A PaisaTrack account that owns transactions and budgets."""

    # Keep the deployed PostgreSQL table name explicit; auth queries use `user`.
    __tablename__ = "user"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)

    transactions = db.relationship(
        "Transaction", back_populates="user", cascade="all, delete-orphan"
    )
    budgets = db.relationship(
        "Budget", back_populates="user", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<User {self.email!r}>"


class Transaction(db.Model):
    """An income or expense entry owned by one user."""

    __tablename__ = "transactions"
    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_transaction_amount_positive"),
        db.CheckConstraint(
            "transaction_type IN ('income', 'expense')",
            name="ck_transaction_type_valid",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    transaction_type = db.Column(db.String(10), nullable=False, index=True)
    category = db.Column(db.String(80), nullable=False, index=True)
    description = db.Column(db.String(500), nullable=False, default="")
    date = db.Column(db.Date, nullable=False, default=date.today, index=True)

    user = db.relationship("User", back_populates="transactions")

    def __repr__(self) -> str:
        return f"<Transaction {self.id} {self.transaction_type} {self.amount}>"


class Budget(db.Model):
    """A per-user spending limit for one category and calendar month."""

    __tablename__ = "budgets"
    __table_args__ = (
        db.CheckConstraint("monthly_limit > 0", name="ck_budget_limit_positive"),
        db.UniqueConstraint("user_id", "category", "month", name="uq_budget_user_category_month"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category = db.Column(db.String(80), nullable=False)
    monthly_limit = db.Column(db.Numeric(12, 2), nullable=False)
    # Stored as YYYY-MM for an unambiguous calendar month.
    month = db.Column(db.String(7), nullable=False, index=True)

    user = db.relationship("User", back_populates="budgets")

    def __repr__(self) -> str:
        return f"<Budget {self.category!r} {self.month} {self.monthly_limit}>"
