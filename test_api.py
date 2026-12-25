import unittest
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import app


class TestDelivery(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(app, "DB", Path(folder.name) / "test.db"))
        self.client = self.enterContext(TestClient(app.create_app()))

    def create(self, scenario="timeout"):
        return self.client.post(
            "/events", json=dict(key="demo", topic="order.created", scenario=scenario)
        )

    def test_concurrent_duplicate(self):
        with ThreadPoolExecutor(4) as pool:
            codes = list(pool.map(lambda _: self.create().status_code, range(4)))
        self.assertEqual(sorted(codes), [200, 200, 200, 201])
        self.assertEqual(len(self.client.get("/events/demo/history").json()), 1)

    def test_payload_conflict(self):
        self.create()
        self.assertEqual(self.create("ok").status_code, 409)

    def test_recovery(self):
        self.assertEqual(self.create().json()["code"], 504)
        self.assertEqual(
            self.client.post("/events/demo/retry").json()["status"], "sent"
        )
        self.assertEqual(self.client.post("/events/demo/retry").status_code, 409)

    def test_limit(self):
        self.create("reject")
        for state in ("retry", "failed"):
            self.assertEqual(
                self.client.post("/events/demo/retry").json()["status"], state
            )
        self.assertEqual(self.client.post("/events/demo/retry").status_code, 409)

    def test_unknown(self):
        self.assertEqual(self.client.post("/events/missing/retry").status_code, 404)

    def test_invalid(self):
        self.assertEqual(self.client.post("/events", json={}).status_code, 422)

    def test_persistence(self):
        self.create("ok")
        app.init()
        self.assertEqual(self.client.get("/events").json()[0]["key"], "demo")
