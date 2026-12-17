"""HTTP routes for PaisaTrack's authenticated finance API."""

from datetime import date
from decimal import Decimal, InvalidOperation
import re

from flask import Blueprint, jsonify, request, session
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from app.models import Budget, Transaction, User
from app.security import get_csrf_token


main = Blueprint("main", __name__)
_TRANSACTION_FIELDS = {"amount", "transaction_type", "category", "description", "date"}
_BUDGET_FIELDS = {"category", "monthly_limit", "month"}
_OVERALL_BUDGET_CATEGORIES = {"overall", "all categories"}
_CENT = Decimal("0.01")
_MAX_AMOUNT = Decimal("9999999999.99")
_EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


@main.get("/health")
def health_check():
    """Check the app and its database connection without exposing details."""
    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.session.rollback()
        return jsonify(
            status="error",
            application="PaisaTrack",
            database="unavailable",
        ), 503
    return jsonify(status="ok", application="PaisaTrack", database="ok"), 200


@main.get("/api/auth/csrf")
def csrf_token():
    """Provide the session token required by all state-changing API calls."""
    response = jsonify(csrf_token=get_csrf_token())
    response.headers["Cache-Control"] = "no-store"
    return response, 200


def _auth_error(message: str, status: int = 400):
    return jsonify(error=message), status


def _profile_json(user: User) -> dict:
    """Serialize only public profile fields; never return password_hash."""
    return {"id": user.id, "name": user.name.strip() or user.email.split("@")[0], "email": user.email}


def _auth_payload() -> dict | None:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None
    return payload


@main.post("/api/auth/register")
def register():
    """Create an account and sign it in."""
    payload = _auth_payload()
    if payload is None:
        return _auth_error("request body must be a JSON object")
    name = payload.get("name")
    email = payload.get("email")
    password = payload.get("password")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        return _auth_error("name must contain between 1 and 100 characters")
    if (
        not isinstance(email, str)
        or len(email.strip()) > 254
        or not _EMAIL_PATTERN.fullmatch(email.strip())
    ):
        return _auth_error("enter a valid email address")
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        return _auth_error("password must be between 8 and 128 characters")

    normalized_email = email.strip().lower()
    if User.query.filter(func.lower(User.email) == normalized_email).first():
        return _auth_error("an account with this email already exists", 409)

    user = User(
        name=name.strip(),
        email=normalized_email,
        password_hash=generate_password_hash(password),
    )
    db.session.add(user)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _auth_error("an account with this email already exists", 409)

    # A fresh signed-in session prevents fixation and gets a new CSRF token.
    session.clear()
    login_user(user)
    return jsonify(
        message="Account created successfully.",
        user=_profile_json(user),
        csrf_token=get_csrf_token(),
    ), 201


@main.post("/api/auth/login")
def login():
    """Authenticate an account using its email and password."""
    payload = _auth_payload()
    if payload is None:
        return _auth_error("request body must be a JSON object")
    email = payload.get("email")
    password = payload.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        return _auth_error("email and password are required")
    normalized_email = email.strip().lower()
    user = User.query.filter(func.lower(User.email) == normalized_email).first()
    try:
        password_matches = user is not None and check_password_hash(user.password_hash, password)
    except (TypeError, ValueError):
        password_matches = False
    if not password_matches:
        return _auth_error("email or password is incorrect", 401)

    session.clear()
    login_user(user)
    return jsonify(
        message="Logged in successfully.",
        user=_profile_json(user),
        csrf_token=get_csrf_token(),
    ), 200


@main.post("/api/auth/logout")
@login_required
def logout():
    """End the current Flask-Login session."""
    logout_user()
    session.clear()
    return jsonify(message="Logged out successfully."), 200


@main.get("/api/auth/profile")
@login_required
def profile():
    """Return the current user's non-sensitive profile fields."""
    return jsonify(user=_profile_json(current_user)), 200


def _error(message: str, status: int = 400):
    return jsonify(error=message), status


def _parse_amount(value) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ValueError("amount must be a positive number with at most 2 decimal places")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("amount must be a positive number with at most 2 decimal places")
    if not amount.is_finite() or amount <= 0 or amount > _MAX_AMOUNT:
        raise ValueError("amount must be greater than 0 and within the supported range")
    try:
        rounded = amount.quantize(_CENT)
    except InvalidOperation:
        raise ValueError("amount must have at most 2 decimal places")
    if rounded != amount:
        raise ValueError("amount must have at most 2 decimal places")
    return rounded


def _parse_date(value) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be an ISO date in YYYY-MM-DD format")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError("date must be an ISO date in YYYY-MM-DD format")
    if parsed.isoformat() != value:
        raise ValueError("date must be an ISO date in YYYY-MM-DD format")
    return parsed


def _parse_month(value: str | None) -> tuple[str, date, date]:
    month_text = date.today().strftime("%Y-%m") if value is None else value
    if not isinstance(month_text, str):
        raise ValueError("month must be in YYYY-MM format")
    try:
        start = date.fromisoformat(f"{month_text}-01")
    except (TypeError, ValueError):
        raise ValueError("month must be in YYYY-MM format")
    if start.strftime("%Y-%m") != month_text:
        raise ValueError("month must be in YYYY-MM format")
    try:
        end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    except ValueError:
        raise ValueError("month is outside the supported date range")
    return month_text, start, end


def _transaction_json(transaction: Transaction) -> dict:
    return {
        "id": transaction.id,
        "user_id": transaction.user_id,
        "amount": f"{transaction.amount:.2f}",
        "transaction_type": transaction.transaction_type,
        "category": transaction.category,
        "description": transaction.description,
        "date": transaction.date.isoformat(),
    }


def _validated_values(payload: dict, *, partial: bool = False) -> dict:
    unknown = set(payload) - _TRANSACTION_FIELDS
    if unknown:
        raise ValueError(f"unsupported field(s): {', '.join(sorted(unknown))}")

    required = {"amount", "transaction_type", "category"}
    if not partial:
        missing = required - payload.keys()
        if missing:
            raise ValueError(f"missing required field(s): {', '.join(sorted(missing))}")

    values = {}
    if "amount" in payload:
        values["amount"] = _parse_amount(payload["amount"])
    if "transaction_type" in payload:
        transaction_type = payload["transaction_type"]
        if transaction_type not in ("income", "expense"):
            raise ValueError("transaction_type must be 'income' or 'expense'")
        values["transaction_type"] = transaction_type
    if "category" in payload:
        category = payload["category"]
        if not isinstance(category, str) or not category.strip() or len(category.strip()) > 80:
            raise ValueError("category must contain between 1 and 80 characters")
        values["category"] = category.strip()
    if "description" in payload:
        description = payload["description"]
        if not isinstance(description, str) or len(description) > 500:
            raise ValueError("description must be a string of at most 500 characters")
        values["description"] = description.strip()
    elif not partial:
        values["description"] = ""
    if "date" in payload:
        values["date"] = _parse_date(payload["date"])
    elif not partial:
        values["date"] = date.today()
    return values


def _month_transactions(month_text: str):
    _, start, end = _parse_month(month_text)
    return Transaction.query.filter(
        Transaction.user_id == current_user.id,
        Transaction.date >= start,
        Transaction.date < end,
    )


@main.route("/api/transactions", methods=["GET", "POST"])
@login_required
def transactions():
    """List the current user's transactions or create one."""
    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _error("request body must be a JSON object")
        try:
            values = _validated_values(payload)
        except ValueError as exc:
            return _error(str(exc))
        transaction = Transaction(user_id=current_user.id, **values)
        db.session.add(transaction)
        db.session.commit()
        return jsonify(transaction=_transaction_json(transaction)), 201

    query = Transaction.query.filter_by(user_id=current_user.id)
    month_text = request.args.get("month")
    if month_text is not None:
        try:
            _, start, end = _parse_month(month_text)
        except ValueError as exc:
            return _error(str(exc))
        query = query.filter(Transaction.date >= start, Transaction.date < end)
    transaction_type = request.args.get("type")
    if transaction_type:
        if transaction_type not in ("income", "expense"):
            return _error("type must be 'income' or 'expense'")
        query = query.filter_by(transaction_type=transaction_type)
    items = query.order_by(Transaction.date.desc(), Transaction.id.desc()).all()
    return jsonify(transactions=[_transaction_json(item) for item in items]), 200


@main.route("/api/transactions/<int:transaction_id>", methods=["GET", "PUT", "PATCH", "DELETE"])
@login_required
def transaction_detail(transaction_id: int):
    """Read, update, or delete one transaction owned by the current user."""
    transaction = Transaction.query.filter_by(
        id=transaction_id, user_id=current_user.id
    ).first()
    if transaction is None:
        return _error("transaction not found", 404)

    if request.method == "GET":
        return jsonify(transaction=_transaction_json(transaction)), 200
    if request.method == "DELETE":
        db.session.delete(transaction)
        db.session.commit()
        return "", 204

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload:
        return _error("request body must be a non-empty JSON object")
    try:
        values = _validated_values(payload, partial=request.method == "PATCH")
    except ValueError as exc:
        return _error(str(exc))
    if request.method == "PUT":
        missing = {"amount", "transaction_type", "category"} - values.keys()
        if missing:
            return _error(f"missing required field(s): {', '.join(sorted(missing))}")
        values.setdefault("description", "")
        values.setdefault("date", transaction.date)
    for key, value in values.items():
        setattr(transaction, key, value)
    db.session.commit()
    return jsonify(transaction=_transaction_json(transaction)), 200


@main.get("/api/summary/monthly")
@login_required
def monthly_summary():
    """Summarize income, expenses, and net total for a calendar month."""
    try:
        month_text, start, end = _parse_month(request.args.get("month"))
    except ValueError as exc:
        return _error(str(exc))
    rows = (
        db.session.query(Transaction.transaction_type, func.sum(Transaction.amount))
        .filter(
            Transaction.user_id == current_user.id,
            Transaction.date >= start,
            Transaction.date < end,
        )
        .group_by(Transaction.transaction_type)
        .all()
    )
    totals = {kind: total or Decimal("0.00") for kind, total in rows}
    income = totals.get("income", Decimal("0.00"))
    expense = totals.get("expense", Decimal("0.00"))
    return jsonify(
        month=month_text,
        income=f"{income:.2f}",
        expense=f"{expense:.2f}",
        net=f"{income - expense:.2f}",
    ), 200


@main.get("/api/summary/categories")
@login_required
def category_expenses():
    """Aggregate the current user's expenses by category for a month."""
    try:
        month_text, start, end = _parse_month(request.args.get("month"))
    except ValueError as exc:
        return _error(str(exc))
    rows = (
        db.session.query(Transaction.category, func.sum(Transaction.amount))
        .filter(
            Transaction.user_id == current_user.id,
            Transaction.transaction_type == "expense",
            Transaction.date >= start,
            Transaction.date < end,
        )
        .group_by(Transaction.category)
        .order_by(Transaction.category.asc())
        .all()
    )
    return jsonify(
        month=month_text,
        categories=[{"category": category, "amount": f"{amount:.2f}"} for category, amount in rows],
    ), 200


def _budget_json(budget: Budget) -> dict:
    return {
        "id": budget.id,
        "user_id": budget.user_id,
        "category": budget.category,
        "monthly_limit": f"{budget.monthly_limit:.2f}",
        "month": budget.month,
    }


def _budget_usage_json(
    budget: Budget,
    expenses_by_category: dict[str, Decimal],
    total_expenses: Decimal,
) -> dict:
    """Add month-matched expense usage to a budget API representation."""
    overall = budget.category.strip().lower() in _OVERALL_BUDGET_CATEGORIES
    used = total_expenses if overall else expenses_by_category.get(budget.category.strip().lower(), Decimal("0.00"))
    limit = Decimal(budget.monthly_limit or 0)
    remaining = limit - used
    percentage = (
        used / limit * Decimal("100")
        if limit > 0
        else Decimal("100.00") if used > 0 else Decimal("0.00")
    )
    return {
        **_budget_json(budget),
        "budget_scope": "overall" if overall else "category",
        "used_amount": f"{used:.2f}",
        "remaining_amount": f"{remaining:.2f}",
        "usage_percentage": f"{percentage:.2f}",
    }


def _validated_budget_values(payload: dict, *, partial: bool = False) -> dict:
    unknown = set(payload) - _BUDGET_FIELDS
    if unknown:
        raise ValueError(f"unsupported field(s): {', '.join(sorted(unknown))}")
    required = _BUDGET_FIELDS
    if not partial:
        missing = required - payload.keys()
        if missing:
            raise ValueError(f"missing required field(s): {', '.join(sorted(missing))}")

    values = {}
    if "category" in payload:
        category = payload["category"]
        if not isinstance(category, str) or not category.strip() or len(category.strip()) > 80:
            raise ValueError("category must contain between 1 and 80 characters")
        values["category"] = category.strip()
    if "monthly_limit" in payload:
        values["monthly_limit"] = _parse_amount(payload["monthly_limit"])
    if "month" in payload:
        month, _, _ = _parse_month(payload["month"])
        values["month"] = month
    return values


@main.route("/api/budgets", methods=["GET", "POST"])
@login_required
def budgets():
    """List the current user's budgets or create a monthly category budget."""
    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _error("request body must be a JSON object")
        try:
            values = _validated_budget_values(payload)
        except ValueError as exc:
            return _error(str(exc))
        budget = Budget(user_id=current_user.id, **values)
        db.session.add(budget)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return _error("a budget already exists for this category and month", 409)
        return jsonify(budget=_budget_json(budget)), 201

    month_text = request.args.get("month")
    budget_query = Budget.query.filter_by(user_id=current_user.id)
    if month_text is not None:
        try:
            month_text, start, end = _parse_month(month_text)
        except ValueError as exc:
            return _error(str(exc))
        budget_query = budget_query.filter_by(month=month_text)

    items = budget_query.order_by(
        Budget.month.desc(), Budget.category.asc()
    ).all()
    if month_text is not None:
        rows = (
            db.session.query(
                func.lower(func.trim(Transaction.category)),
                func.sum(Transaction.amount),
            )
            .filter(
                Transaction.user_id == current_user.id,
                Transaction.transaction_type == "expense",
                Transaction.date >= start,
                Transaction.date < end,
            )
            .group_by(func.lower(func.trim(Transaction.category)))
            .all()
        )
        expenses_by_category = {
            category: Decimal(amount or 0) for category, amount in rows
        }
        total_expenses = sum(expenses_by_category.values(), Decimal("0.00"))
        return jsonify(
            month=month_text,
            budgets=[
                _budget_usage_json(item, expenses_by_category, total_expenses)
                for item in items
            ],
        ), 200
    return jsonify(budgets=[_budget_json(item) for item in items]), 200


@main.route("/api/budgets/<int:budget_id>", methods=["GET", "PUT", "PATCH", "DELETE"])
@login_required
def budget_detail(budget_id: int):
    """Read, update, or delete a budget owned by the current user."""
    budget = Budget.query.filter_by(id=budget_id, user_id=current_user.id).first()
    if budget is None:
        return _error("budget not found", 404)
    if request.method == "GET":
        return jsonify(budget=_budget_json(budget)), 200
    if request.method == "DELETE":
        db.session.delete(budget)
        db.session.commit()
        return "", 204

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not payload:
        return _error("request body must be a non-empty JSON object")
    try:
        values = _validated_budget_values(payload, partial=request.method == "PATCH")
    except ValueError as exc:
        return _error(str(exc))
    for key, value in values.items():
        setattr(budget, key, value)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _error("a budget already exists for this category and month", 409)
    return jsonify(budget=_budget_json(budget)), 200
