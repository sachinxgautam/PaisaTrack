"""Tests for local and Supabase PostgreSQL engine configuration."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, PropertyMock, patch

from sqlalchemy import create_engine, inspect as sqlalchemy_inspect, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

import app as paisatrack_app
from app import _database_engine_configuration, create_app, db
from app.models import Budget, Transaction, User


class DatabaseConfigurationTests(unittest.TestCase):
    def test_initializer_script_can_verify_registration_and_clean_up_test_user(self):
        with tempfile.TemporaryDirectory() as directory:
            database_path = (Path(directory) / "initializer.sqlite").as_posix()
            database_url = f"sqlite:///{database_path}"
            environment = os.environ.copy()
            environment["DATABASE_URL"] = database_url
            environment["SECRET_KEY"] = "initializer-test-key"
            environment.pop("VERCEL", None)
            environment.pop("VERCEL_ENV", None)
            script_path = Path(__file__).resolve().parents[1] / "scripts" / "init_database.py"

            result = subprocess.run(
                [sys.executable, str(script_path), "--verify-registration"],
                check=False,
                capture_output=True,
                text=True,
                env=environment,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Registration endpoint verified", result.stdout)

            engine = create_engine(database_url)
            try:
                self.assertTrue(
                    {"user", "transactions", "budgets"}.issubset(
                        sqlalchemy_inspect(engine).get_table_names()
                    )
                )
                with engine.connect() as connection:
                    user_count = connection.exec_driver_sql('SELECT COUNT(*) FROM "user"').scalar_one()
                self.assertEqual(user_count, 0)
            finally:
                engine.dispose()

    def test_explicit_init_db_command_is_idempotent_and_enables_registration(self):
        app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "SECRET_KEY": "schema-test-key",
            }
        )
        with app.app_context():
            db.drop_all()

        runner = app.test_cli_runner()
        first = runner.invoke(args=["init-db"])
        second = runner.invoke(args=["init-db"])
        self.assertEqual(first.exit_code, 0, first.output)
        self.assertEqual(second.exit_code, 0, second.output)

        with app.app_context():
            inspector = sqlalchemy_inspect(db.engine)
            self.assertEqual(User.__tablename__, "user")
            self.assertTrue({"user", "transactions", "budgets"}.issubset(inspector.get_table_names()))
            self.assertEqual(set(db.metadata.tables), {"user", "transactions", "budgets"})
            for table in ("transactions", "budgets"):
                foreign_keys = inspector.get_foreign_keys(table)
                self.assertTrue(any(key["referred_table"] == "user" for key in foreign_keys))
            self.assertTrue(
                {item["name"] for item in inspector.get_check_constraints("transactions")}
                >= {"ck_transaction_amount_positive", "ck_transaction_type_valid"}
            )
            self.assertIn(
                "uq_budget_user_category_month",
                {item["name"] for item in inspector.get_unique_constraints("budgets")},
            )
            user_indexes = inspector.get_indexes("user")
            self.assertTrue(
                any(index.get("unique") and index["column_names"] == ["email"] for index in user_indexes)
            )
            transaction_index_columns = {
                column
                for index in inspector.get_indexes("transactions")
                for column in index["column_names"]
            }
            self.assertTrue({"user_id", "transaction_type", "category", "date"}.issubset(transaction_index_columns))

        client = app.test_client()
        csrf_token = client.get("/api/auth/csrf").json["csrf_token"]
        response = client.post(
            "/api/auth/register",
            json={"name": "Schema User", "email": "schema@example.test", "password": "schema-password-1"},
            headers={"X-CSRF-Token": csrf_token},
        )
        self.assertEqual(response.status_code, 201, response.get_json())
        with app.app_context():
            self.assertEqual(User.query.filter_by(email="schema@example.test").count(), 1)
            db.session.remove()
            db.engine.dispose()

    def test_sqlite_url_and_options_are_preserved(self):
        options = {"pool_pre_ping": True}
        url, engine_options = _database_engine_configuration(
            "sqlite:///instance/paisatrack.db", options
        )

        self.assertEqual(url.get_backend_name(), "sqlite")
        self.assertEqual(engine_options, options)

    def test_supabase_shared_transaction_pooler_uses_psycopg_null_pool(self):
        url, engine_options = _database_engine_configuration(
            "postgresql://postgres.project-ref@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
        )

        self.assertEqual(url.drivername, "postgresql+psycopg")
        self.assertEqual(url.query["sslmode"], "require")
        self.assertEqual(url.query["connect_timeout"], "10")
        self.assertIs(engine_options["poolclass"], NullPool)
        self.assertIsNone(engine_options["connect_args"]["prepare_threshold"])
        self.assertNotIn("pool_size", engine_options)
        self.assertNotIn("pool_pre_ping", engine_options)

    def test_legacy_postgres_scheme_is_supported(self):
        url, engine_options = _database_engine_configuration(
            "postgres://user:password@db.example.test:5432/paisatrack"
        )

        self.assertEqual(url.drivername, "postgresql+psycopg")
        self.assertEqual(url.host, "db.example.test")
        self.assertEqual(url.query["sslmode"], "require")
        self.assertEqual(url.query["connect_timeout"], "10")
        self.assertTrue(engine_options["pool_pre_ping"])
        self.assertEqual(engine_options["pool_size"], 1)
        self.assertEqual(engine_options["max_overflow"], 0)

    def test_existing_ssl_mode_and_custom_connect_args_are_preserved(self):
        url, engine_options = _database_engine_configuration(
            "postgresql://user@db.example.test/paisatrack?sslmode=verify-full",
            {"connect_args": {"application_name": "paisatrack-test"}},
        )

        self.assertEqual(url.query["sslmode"], "verify-full")
        self.assertEqual(
            engine_options["connect_args"], {"application_name": "paisatrack-test"}
        )

    def test_app_factory_reads_supabase_pooler_url_from_environment(self):
        database_url = (
            "postgresql://postgres.project-ref@"
            "aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
        )
        with (
            patch.dict(os.environ, {"DATABASE_URL": database_url}),
            patch.object(db, "create_all"),
            patch.object(paisatrack_app, "inspect") as inspect_database,
        ):
            inspect_database.return_value.get_table_names.return_value = []
            app = create_app({"TESTING": True})

        try:
            with app.app_context():
                engine = db.engine
                self.assertEqual(engine.dialect.driver, "psycopg")
                self.assertIsInstance(engine.pool, NullPool)
                self.assertEqual(engine.url.query["sslmode"], "require")
                self.assertEqual(engine.url.query["connect_timeout"], "10")
                engine.dispose()
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()

    def test_vercel_requires_database_url_instead_of_falling_back_to_sqlite(self):
        environment = {
            "VERCEL": "1",
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": "true",
        }
        with patch.dict(os.environ, environment):
            os.environ.pop("DATABASE_URL", None)
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL is required on Vercel"):
                create_app()

    def test_vercel_uses_pooler_without_startup_schema_changes(self):
        environment = {
            "VERCEL": "1",
            "DATABASE_URL": (
                "postgresql://postgres.project-ref@"
                "aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
            ),
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": "true",
        }
        with (
            patch.dict(os.environ, environment),
            patch.object(db, "create_all") as create_all,
            patch.object(paisatrack_app, "inspect") as inspect_database,
        ):
            app = create_app({"TESTING": True})

        create_all.assert_not_called()
        inspect_database.assert_not_called()
        self.assertTrue(app.config["SESSION_COOKIE_SECURE"])
        self.assertIn("init-db", app.cli.commands)

    def test_vercel_rejects_sqlite_and_non_pooler_database_urls(self):
        environment = {
            "VERCEL": "1",
            "SECRET_KEY": "test-secret",
            "SESSION_COOKIE_SECURE": "true",
        }
        with patch.dict(os.environ, environment):
            for database_url in (
                "sqlite:///paisatrack.db",
                "postgresql://user@db.example.test:5432/paisatrack",
            ):
                with self.subTest(database_url=database_url):
                    os.environ["DATABASE_URL"] = database_url
                    with self.assertRaisesRegex(
                        RuntimeError, "Supabase PostgreSQL|Supabase shared transaction pooler"
                    ):
                        create_app()

    def test_blank_database_url_falls_back_to_sqlite(self):
        with (
            patch.dict(os.environ, {"DATABASE_URL": ""}),
            patch.object(db, "create_all"),
            patch.object(paisatrack_app, "inspect") as inspect_database,
        ):
            inspect_database.return_value.get_table_names.return_value = [
                "user", "transactions", "budgets"
            ]
            inspect_database.return_value.get_columns.return_value = [{"name": "name"}]
            app = create_app({"TESTING": True})

        try:
            self.assertEqual(
                make_url(app.config["SQLALCHEMY_DATABASE_URI"]).get_backend_name(),
                "sqlite",
            )
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()

    def test_startup_table_initialization_preserves_existing_finance_data(self):
        with tempfile.TemporaryDirectory() as directory:
            sqlite_path = (Path(directory) / "existing-data.sqlite").as_posix()
            database_url = f"sqlite:///{sqlite_path}"
            config = {"TESTING": True, "SQLALCHEMY_DATABASE_URI": database_url}

            first_app = create_app(config)
            with first_app.app_context():
                user = User(
                    name="Existing User",
                    email="existing@example.test",
                    password_hash="test-hash",
                )
                db.session.add(user)
                db.session.flush()
                db.session.add(
                    Transaction(
                        user_id=user.id,
                        amount="12.50",
                        transaction_type="expense",
                        category="Food",
                    )
                )
                db.session.add(
                    Budget(
                        user_id=user.id,
                        category="Food",
                        monthly_limit="100.00",
                        month="2026-12",
                    )
                )
                db.session.commit()
                db.session.remove()
                db.engine.dispose()

            restarted_app = create_app(config)
            try:
                with restarted_app.app_context():
                    self.assertEqual(User.query.count(), 1)
                    self.assertEqual(Transaction.query.count(), 1)
                    self.assertEqual(Budget.query.count(), 1)
            finally:
                with restarted_app.app_context():
                    db.session.remove()
                    db.engine.dispose()

    def test_first_request_initializes_missing_schema_and_preserves_data(self):
        with tempfile.TemporaryDirectory() as directory:
            sqlite_path = (Path(directory) / "lazy-init.sqlite").as_posix()
            database_url = f"sqlite:///{sqlite_path}"
            app = create_app(
                {
                    "TESTING": True,
                    "SQLALCHEMY_DATABASE_URI": database_url,
                    "SECRET_KEY": "lazy-schema-key",
                }
            )
            try:
                with app.app_context():
                    db.drop_all()
                    self.assertEqual(sqlalchemy_inspect(db.engine).get_table_names(), [])

                client = app.test_client()
                csrf_token = client.get("/api/auth/csrf").json["csrf_token"]
                register = client.post(
                    "/api/auth/register",
                    json={
                        "name": "Lazy Init",
                        "email": "lazy@example.test",
                        "password": "lazy-password-1",
                    },
                    headers={"X-CSRF-Token": csrf_token},
                )
                self.assertEqual(register.status_code, 201, register.get_json())
                self.assertTrue(app.extensions.get("paisatrack_schema_ready"))

                with app.app_context():
                    self.assertTrue(
                        {"user", "transactions", "budgets"}.issubset(
                            sqlalchemy_inspect(db.engine).get_table_names()
                        )
                    )
                    self.assertEqual(User.query.count(), 1)
            finally:
                with app.app_context():
                    db.session.remove()
                    db.engine.dispose()

    def test_postgres_schema_initialization_uses_advisory_lock_when_tables_missing(self):
        app = create_app(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "SECRET_KEY": "lock-test-key",
            }
        )
        try:
            with app.app_context():
                fake_connection = MagicMock()
                fake_begin = MagicMock()
                fake_begin.__enter__.return_value = fake_connection
                fake_begin.__exit__.return_value = False

                first_inspector = MagicMock()
                first_inspector.get_table_names.return_value = []
                conn_inspector = MagicMock()
                conn_inspector.get_table_names.return_value = ["user", "transactions", "budgets"]
                conn_inspector.get_columns.return_value = [{"name": "name"}]
                final_inspector = MagicMock()
                final_inspector.get_table_names.return_value = ["user", "transactions", "budgets"]

                fake_engine = MagicMock()
                fake_engine.dialect.name = "postgresql"
                fake_engine.begin.return_value = fake_begin

                with (
                    patch.object(type(db), "engine", new_callable=PropertyMock, return_value=fake_engine),
                    patch.object(
                        paisatrack_app,
                        "inspect",
                        side_effect=[first_inspector, conn_inspector, final_inspector],
                    ),
                    patch.object(db.metadata, "create_all") as create_all,
                ):
                    paisatrack_app._initialize_schema()

                fake_connection.execute.assert_called_once()
                sql_text = str(fake_connection.execute.call_args.args[0])
                self.assertIn("pg_advisory_xact_lock", sql_text)
                create_all.assert_called_once_with(bind=fake_connection, checkfirst=True)
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()

    def test_database_url_with_encoded_special_characters_is_preserved(self):
        encoded_url = (
            "postgresql://postgres.proj:p%40ss%23word%3A1%2F2@"
            "aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
        )
        url, _ = _database_engine_configuration(encoded_url)
        self.assertEqual(url.password, "p@ss#word:1/2")
        self.assertEqual(url.host, "aws-0-ap-south-1.pooler.supabase.com")
        self.assertEqual(url.port, 6543)

    def test_api_returns_503_json_on_schema_initialization_failure(self):
        app = create_app(
            {
                "TESTING": False,
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "SECRET_KEY": "error-handler-key",
            }
        )
        try:
            client = app.test_client()
            with patch.object(
                paisatrack_app,
                "_ensure_schema_ready",
                side_effect=SQLAlchemyError("connection timed out"),
            ):
                response = client.get("/api/auth/csrf")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(
                response.get_json(),
                {"error": "Database is temporarily unavailable. Please try again."},
            )
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()


if __name__ == "__main__":
    unittest.main()
