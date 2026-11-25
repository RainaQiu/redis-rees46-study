import importlib
import json
import sqlite3
import sys
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path

import redis

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import queries
from tests.test_queries import create_fixture


class CacheAsideIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.redis_client = redis.Redis(host="127.0.0.1", port=6379, db=0, decode_responses=False)
        if not cls.redis_client.ping():
            raise RuntimeError("Redis PING did not return true")

    @classmethod
    def tearDownClass(cls):
        cls.redis_client.close()

    def load_cache_service(self):
        try:
            return importlib.import_module("cache_service")
        except ModuleNotFoundError:
            self.fail("cache_service module is not implemented")

    def test_first_request_misses_and_second_request_hits_without_sql(self):
        """Catches treating a hit as a backend query or returning a different JSON response."""
        cache_service = self.load_cache_service()
        namespace = f"test-b4-{uuid.uuid4().hex}"
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "fixture.db"
            create_fixture(database)
            service = cache_service.CacheAsideService(
                database, self.redis_client, scale="S", namespace=namespace,
                ttl_seconds=300, query_version="v1",
            )
            keys = []
            try:
                first = service.execute("q1", " Brand ", "2019-12-01", "2019-12-03")
                keys.append(first.cache_key)
                second = service.execute("q1", "brand", "2019-12-01", "2019-12-03")
                with closing(sqlite3.connect(database)) as conn:
                    expected = queries.serialize_response(
                        queries.brand_summary(conn, "preagg", "brand", "2019-12-01", "2019-12-03")
                    )
                self.assertEqual(first.response_bytes, expected)
                self.assertEqual(second.response_bytes, expected)
                self.assertFalse(first.cache_hit)
                self.assertEqual(first.backend_queries, 1)
                self.assertGreaterEqual(first.sql_execution_ms, 0)
                self.assertEqual(first.parameters.get("brand_input"), " Brand ")
                self.assertEqual(first.parameters.get("brand_normalized"), "brand")
                self.assertTrue(second.cache_hit)
                self.assertEqual(second.backend_queries, 0)
                self.assertEqual(second.sql_execution_ms, 0.0)
                self.assertEqual(first.cache_key, second.cache_key)
                self.assertEqual(self.redis_client.get(first.cache_key), expected)
                self.assertGreater(self.redis_client.ttl(first.cache_key), 0)
            finally:
                service.close()
                if keys:
                    self.redis_client.delete(*set(keys))

    def test_namespace_query_type_and_k_do_not_share_cache_entries(self):
        """Catches cache-key collisions across runs, query types, or Top-K parameters."""
        cache_service = self.load_cache_service()
        namespace_a = f"test-b4-a-{uuid.uuid4().hex}"
        namespace_b = f"test-b4-b-{uuid.uuid4().hex}"
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "fixture.db"
            create_fixture(database)
            service_a = cache_service.CacheAsideService(database, self.redis_client, "S", namespace_a, 300, "v1")
            service_b = cache_service.CacheAsideService(database, self.redis_client, "S", namespace_b, 300, "v1")
            keys = []
            try:
                a_q1 = service_a.execute("q1", "brand", "2019-12-01", "2019-12-03")
                a_q2_k2 = service_a.execute("q2", "brand", "2019-12-01", "2019-12-03", 2)
                a_q2_k3 = service_a.execute("q2", "brand", "2019-12-01", "2019-12-03", 3)
                b_q2_k2 = service_b.execute("q2", "brand", "2019-12-01", "2019-12-03", 2)
                keys.extend([a_q1.cache_key, a_q2_k2.cache_key, a_q2_k3.cache_key, b_q2_k2.cache_key])
                self.assertEqual(len(set(keys)), 4)
                self.assertTrue(all(not item.cache_hit for item in (a_q1, a_q2_k2, a_q2_k3, b_q2_k2)))
                self.assertEqual(json.loads(a_q2_k2.response_bytes), [
                    {"product_id": 5, "purchase_event_count": 1, "purchase_value_cents": 300},
                    {"product_id": 999, "purchase_event_count": 1, "purchase_value_cents": 100},
                ])
                self.assertEqual(len(json.loads(a_q2_k3.response_bytes)), 3)
            finally:
                service_a.close()
                service_b.close()
                if keys:
                    self.redis_client.delete(*set(keys))


if __name__ == "__main__":
    unittest.main()
