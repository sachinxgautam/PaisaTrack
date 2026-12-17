"""Flask application factory and extension setup for PaisaTrack."""

import os
import secrets
import threading
from pathlib import Path

from click import ClickException
from flask import Flask, jsonify, redirect, request, url_for
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool


db = SQLAlchemy()
login_manager = LoginManager()

_TRUE_ENV_VALUES = {"1", "true", "yes", "on"}
_REQUIRED_TABLES = {"user", "transactions", "budgets"}
_SCHEMA_LOCK_ID = 74617361


def _is_vercel_environment() -> bool:
    """Return whether this process is running in a Vercel deployment."""
    return (
        os.environ.get("VERCEL", "").strip().lower() in _TRUE_ENV_VALUES
        or bool(os.environ.get("VERCEL_ENV", "").strip())
    )


def _initialize_schema() -> None:
    """Idempotently create missing tables and apply the additive name update."""
    # Import every model before create_all so its metadata contains the full
    # schema even when this command runs independently of a request route.
    from app.models import Budget, Transaction, User  # noqa: F401

    table_inspector = inspect(db.engine)
    existing_tables = set(table_inspector.get_table_names())
    needs_name_column = (
        "user" in existing_tables
        and "name" not in {column["name"] for column in table_inspector.get_columns("user")}
    )
    if _REQUIRED_TABLES.issubset(existing_tables) and not needs_name_column:
        return

    with db.engine.begin() as connection:
        if db.engine.dialect.name == "postgresql":
            # Serialize cold-start DDL across concurrent serverless instances
            # using a transaction-scoped lock compatible with Supavisor pooler.
            connection.execute(
                text("SELECT pg_advisory_xact_lock(:lock_id)"),
                {"lock_id": _SCHEMA_LOCK_ID},
            )
        db.metadata.create_all(bind=connection, checkfirst=True)
        # Add the Phase 3 name field to existing Phase 2 databases without
        # discarding accounts or financial records.
        conn_inspector = inspect(connection)
        if "user" in set(conn_inspector.get_table_names()):
            user_columns = {
                column["name"] for column in conn_inspector.get_columns("user")
            }
            if "name" not in user_columns:
                connection.execute(
                    text('ALTER TABLE "user" ADD COLUMN name VARCHAR(100) NOT NULL DEFAULT \'\'')
                )

    missing_tables = _REQUIRED_TABLES - set(inspect(db.engine).get_table_names())
    if missing_tables:
        raise RuntimeError(
            "Schema initialization did not create required tables: "
            + ", ".join(sorted(missing_tables))
        )


def _ensure_schema_ready(app: Flask) -> None:
    """Initialize missing schema once per app instance without touching existing data."""
    if app.extensions.get("paisatrack_schema_ready"):
        return
    lock = app.extensions.setdefault("paisatrack_schema_lock", threading.Lock())
    with lock:
        if app.extensions.get("paisatrack_schema_ready"):
            return
        _initialize_schema()
        app.extensions["paisatrack_schema_ready"] = True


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
    is_vercel = _is_vercel_environment()
    database_url_from_env = os.environ.get("DATABASE_URL", "").strip()
    secret_key_from_env = os.environ.get("SECRET_KEY", "").strip()
    if is_vercel and not database_url_from_env:
        raise RuntimeError(
            "DATABASE_URL is required on Vercel. Configure the Supabase PostgreSQL "
            "shared transaction pooler URL (port 6543)."
        )
    if is_vercel and not secret_key_from_env:
        raise RuntimeError("SECRET_KEY is required on Vercel for stable secure sessions.")
    if is_vercel and os.environ.get("SESSION_COOKIE_SECURE", "true").strip().lower() not in _TRUE_ENV_VALUES:
        raise RuntimeError("SESSION_COOKIE_SECURE must be true on Vercel.")

    app = Flask(
        __name__,
        template_folder="templates",
        # Vercel serves project-level public/ assets through its CDN. Point
        # Flask at the same directory so local development keeps `/static/*`.
        static_folder=str(Path(__file__).resolve().parent.parent / "public" / "static"),
        static_url_path="/static",
        instance_relative_config=True,
    )

    # Keep SQLite data out of the source tree. The generated key is only a
    # local-development convenience; Vercel requires a persistent configured key.
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=database_url_from_env or "sqlite:///paisatrack.db",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=(
            is_vercel
            or os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower()
            in _TRUE_ENV_VALUES
        ),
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

    if is_vercel:
        if database_url.get_backend_name() != "postgresql":
            raise RuntimeError("Vercel requires DATABASE_URL to point to Supabase PostgreSQL.")
        if not (database_url.host or "").lower().endswith(".pooler.supabase.com") or database_url.port != 6543:
            raise RuntimeError(
                "On Vercel, DATABASE_URL must use the Supabase shared transaction pooler on port 6543."
            )

    if not is_vercel:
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

    @app.before_request
    def ensure_schema_on_first_request():
        if request.endpoint == "static" or request.path == "/health":
            return None
        try:
            _ensure_schema_ready(app)
        except (SQLAlchemyError, RuntimeError):
            db.session.rollback()
            if request.path.startswith("/api/"):
                return jsonify(
                    error="Database is temporarily unavailable. Please try again."
                ), 503
            return "Database is temporarily unavailable. Please try again.", 503
        return None

    @app.errorhandler(SQLAlchemyError)
    def handle_database_error(_error: SQLAlchemyError):
        db.session.rollback()
        if request.path.startswith("/api/"):
            return jsonify(error="A database error occurred. Please try again."), 503
        return "A database error occurred. Please try again.", 503

    @app.cli.command("init-db")
    def init_db_command() -> None:
        """Create missing tables safely; never drop or reset existing data."""
        try:
            _initialize_schema()
        except (SQLAlchemyError, RuntimeError):
            db.session.rollback()
            raise ClickException(
                "Database schema initialization failed. Check DATABASE_URL, "
                "network access, and database schema privileges."
            ) from None
        print("Database schema initialized; existing tables and records were preserved.")

    # SQLite is convenient for local development and can be initialized on
    # startup. Production schema changes run explicitly via `flask init-db`.
    if not is_vercel and database_url.get_backend_name() == "sqlite":
        with app.app_context():
            _initialize_schema()

    return app
