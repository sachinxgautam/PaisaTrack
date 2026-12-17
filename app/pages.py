"""HTML page routes for the PaisaTrack frontend."""

from flask import Blueprint, redirect, render_template, url_for
from flask_login import current_user, login_required


pages = Blueprint("pages", __name__)


@pages.get("/")
def home():
    if current_user.is_authenticated:
        return redirect(url_for("pages.dashboard_page"))
    return redirect(url_for("pages.login_page"))


@pages.get("/login")
def login_page():
    if current_user.is_authenticated:
        return redirect(url_for("pages.dashboard_page"))
    return render_template("auth.html", mode="login")


@pages.get("/register")
def register_page():
    if current_user.is_authenticated:
        return redirect(url_for("pages.dashboard_page"))
    return render_template("auth.html", mode="register")


@pages.get("/dashboard")
@login_required
def dashboard_page():
    return render_template("dashboard.html", active_page="dashboard", page_title="Overview")


@pages.get("/transactions")
@login_required
def transactions_page():
    return render_template("transactions.html", active_page="transactions", page_title="Transactions")


@pages.get("/budgets")
@login_required
def budgets_page():
    return render_template("budgets.html", active_page="budgets", page_title="Budgets")


@pages.get("/analytics")
@login_required
def analytics_page():
    return render_template("analytics.html", active_page="analytics", page_title="Analytics")


@pages.get("/settings")
@login_required
def settings_page():
    return render_template("settings.html", active_page="settings", page_title="Settings")
