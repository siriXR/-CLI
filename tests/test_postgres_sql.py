from __future__ import annotations

import unittest

from syncctl.demo import build_demo_job
from syncctl.postgres.sql import high_watermark_query, quote_table, source_batch_query, upsert_query


class PostgresSqlTests(unittest.TestCase):
    def test_composite_read_uses_tuple_keyset_range_and_stable_order(self) -> None:
        query = source_batch_query(build_demo_job())
        self.assertIn('("updated_at", "id") > (%s, %s)', query)
        self.assertIn('ORDER BY "updated_at" ASC, "id" ASC', query)
        self.assertTrue(query.endswith("LIMIT %s"))

    def test_upsert_uses_unique_key_conflict_target(self) -> None:
        query = upsert_query(build_demo_job(), ("id", "amount", "updated_at"))
        self.assertIn('ON CONFLICT ("id") DO UPDATE SET', query)
        self.assertIn('"amount" = EXCLUDED."amount"', query)

    def test_unsafe_dynamic_identifier_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            quote_table('orders; DROP TABLE orders')

    def test_high_watermark_is_descending(self) -> None:
        self.assertIn('ORDER BY "updated_at" DESC, "id" DESC', high_watermark_query(build_demo_job()))
