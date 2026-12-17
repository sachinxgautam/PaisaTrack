"""Flask application factory and extension setup for PaisaTrack."""

import os
import secrets
from pathlib import Path

from flask import Flask, jsonify, redirect, request, url_for
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.pool import NullPool


db = SQLAlchemy()
login_manager = LoginManager()


def _database_engine_configuration(
    database_uri: str | URL, base_options: dict | None = None
) -> tuple[URL, dict]:
    """Normalize database URLs and tune PostgreSQL connections for deployment."""
    if isinstance(database_uri, str) and database_uri.startswith("postgres://"):
        database_uri = "postgresql://" + database_uri.removeprefix("postgres://")

    url = make_url(database_uri)
    engine_options = dict(base_options or {})
    if url.get_backend_name() != "postgresql":
        return url, engine_options

    # The psycopg 3 driver is installed for deployment. Normalize standard
    # PostgreSQL URLs (including the Supabase URL format) to use it explicitly.
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")

    query = dict(url.query)
    query.setdefault("sslmode", "require")
    query.setdefault("connect_timeout", "10")
    url = url.set(query=query)

    # A small, health-checked local pool is suitable for persistent PostgreSQL
    # hosts. Vercel's short-lived functions use the Supabase shared transaction
    # pooler, where each invocation should release its client connection.
    engine_options.setdefault("pool_pre_ping", True)
    engine_options.setdefault("pool_recycle", 300)
    engine_options.setdefault("pool_size", 1)
    engine_options.setdefault("max_overflow", 0)

    is_supabase_transaction_pooler = (
        (url.host or "").lower().endswith(".pooler.supabase.com")
        and url.port == 6543
    )
    if is_supabase_transaction_pooler:
        engine_options.pop("pool_pre_ping", None)
        engine_options.pop("pool_recycle", None)
        engine_options.pop("pool_size", None)
        engine_options.pop("max_overflow", None)
        engine_options.pop("pool_timeout", None)
        engine_options["poolclass"] = NullPool

        connect_args = dict(engine_options.get("connect_args", {}))
        # Supavisor transaction mode does not support prepared statements.
        connect_args["prepare_threshold"] = None
        engine_options["connect_args"] = connect_args

    return url, engine_options


def create_app(config_overrides: dict | None = None) -> Flask:
    """Create and configure a PaisaTrack application instance."""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
        instance_relative_config=True,
    )

    # Keep SQLite data out of the source tree. SECRET_KEY can be provided in
    # the environment; the generated fallback is suitable for local startup.
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL") or "sqlite:///paisatrack.db",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower()
        in {"1", "true", "yes"},
    )
    if config_overrides:
        app.config.update(config_overrides)

    database_url, engine_options = _database_engine_configuration(
        app.config["SQLALCHEMY_DATABASE_URI"],
        app.config.get("SQLALCHEMY_ENGINE_OPTIONS"),
    )
    app.config["SQLALCHEMY_DATABASE_URI"] = database_url.render_as_string(
        hide_password=False
    )
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = engine_options

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)

    from app.models import User
    from app.pages import pages
    from app.routes import main
    from app.security import install_csrf_protection

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/"):
            return jsonify(error="Authentication required. Please sign in."), 401
        return redirect(url_for("pages.login_page"))

    app.register_blueprint(main)
    app.register_blueprint(pages)
    install_csrf_protection(app)

    # Create the small initial schema so a fresh checkout starts immediately.
    with app.app_context():
        db.create_all()
        # Add the Phase 3 name field to existing Phase 2 databases without
        # discarding accounts or financial records.
        if "user" in inspect(db.engine).get_table_names():
            user_columns = {column["name"] for column in inspect(db.engine).get_columns("user")}
            if "name" not in user_columns:
                with db.engine.begin() as connection:
                    connection.execute(
                        text("ALTER TABLE \"user\" ADD COLUMN name VARCHAR(100) NOT NULL DEFAULT ''")
                    )

    return app
