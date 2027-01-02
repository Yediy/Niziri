"""Standalone worker tests; also runnable directly with unittest and asyncpg only."""
import asyncio
import datetime as dt
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.workers.revenuecat_webhook_worker import _worker_config, _validate_billing_role, _main
from app.domain import revenuecat_entitlement_processor as processor

class WorkerReleaseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = {"ENVIRONMENT": "staging", "REVENUECAT_BILLING_ENABLED": "true",
                    "REVENUECAT_ENTITLEMENT_ID": "niziri",
                    "REVENUECAT_BILLING_DATABASE_URL": "postgresql://skincare_billing_runtime:local-test@db.invalid/test"}
    def test_worker_config_uses_only_dedicated_variables(self):
        self.assertEqual(_worker_config(self.env), (self.env["REVENUECAT_BILLING_DATABASE_URL"], "niziri"))
    def test_missing_and_wrong_scope_refused(self):
        for key, value in [("ENVIRONMENT", ""), ("REVENUECAT_BILLING_ENABLED", "false"),
                           ("REVENUECAT_ENTITLEMENT_ID", ""), ("REVENUECAT_BILLING_DATABASE_URL", ""),
                           ("REVENUECAT_BILLING_DATABASE_URL", "postgresql://postgres:fake@db.invalid/test"),
                           ("REVENUECAT_BILLING_DATABASE_URL", "postgresql://skincare_billing:fake@db.invalid/test"),
                           ("REVENUECAT_BILLING_DATABASE_URL", "postgresql://skincare_billing_runtime:skincare_billing_dev_only@db.invalid/test")]:
            with self.subTest(key=key, value=value), self.assertRaises(RuntimeError):
                _worker_config({**self.env, key: value})
    async def test_disabled_worker_never_connects(self):
        with patch.dict("os.environ", {**self.env, "REVENUECAT_BILLING_ENABLED": "false"}, clear=True), patch("asyncpg.create_pool", new_callable=AsyncMock) as pool:
            with self.assertRaises(RuntimeError):
                await _main()
            pool.assert_not_awaited()
    async def test_explicit_entitlement_not_relevant(self):
        row = {"processing_status": "RECEIVED", "payload_json": {"event": {"entitlement_ids": ["premium"]}},
               "event_type": "INITIAL_PURCHASE", "environment": "SANDBOX",
               "event_timestamp": dt.datetime.now(dt.timezone.utc), "revenuecat_event_id": "fake-event"}
        event_id = uuid4()
        with patch.object(processor.revenuecat_repository, "get_event", AsyncMock(return_value=row)), patch.object(processor.revenuecat_repository, "mark_event_result", AsyncMock()) as mark, patch.object(processor.revenuecat_repository, "apply_entitlement_projection", AsyncMock()) as apply:
            await processor.process_webhook_event(object(), event_id, entitlement_identifier="niziri")
            apply.assert_not_awaited()
            self.assertEqual(mark.await_args.kwargs["status"], processor.revenuecat_repository.NOT_RELEVANT)
    async def test_role_refusal(self):
        conn = SimpleNamespace(fetchval=AsyncMock(return_value=False))
        class Acquire:
            async def __aenter__(self): return conn
            async def __aexit__(self,*_): pass
        with self.assertRaises(RuntimeError): await _validate_billing_role(SimpleNamespace(acquire=Acquire))
