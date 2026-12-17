"""Tests for local and Supabase PostgreSQL engine configuration."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sqlalchemy import make_url
from sqlalchemy.pool import NullPool

import app as paisatrack_app
from app import _database_engine_configuration, create_app, db
from app.models import Budget, Transaction, User


class DatabaseConfigurationTests(unittest.TestCase):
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
            inspect_database.return_value.get_table_names.return_value = []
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


if __name__ == "__main__":
    unittest.main()
