"""Tests for local and Supabase PostgreSQL engine configuration."""

import unittest

from sqlalchemy.pool import NullPool

from app import _database_engine_configuration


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
            "postgresql://postgres.project-ref:encoded-password@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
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
            "postgresql://user:password@db.example.test/paisatrack?sslmode=verify-full",
            {"connect_args": {"application_name": "paisatrack-test"}},
        )

        self.assertEqual(url.query["sslmode"], "verify-full")
        self.assertEqual(
            engine_options["connect_args"], {"application_name": "paisatrack-test"}
        )


if __name__ == "__main__":
    unittest.main()
