import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from backend.drafts import generate
from backend.main import ACTIONS, CHECKLIST, REASONS, Store, blockers, eligible


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(directory) / "workflow.sqlite3")
        self.data = {
            "order_number": "ORDER-DEMO", "customer_name": "Example Customer",
            "email": "customer@example.invalid", "delivery_address": "1 Example Street",
            "pincode": "000000", "courier_partner": "Demo Courier", "attempt_date": date.today(),
            "failure_reason": REASONS[0], "owner": "Analyst", "address_verified": True,
            "customer_confirmed": True, "courier_remarks": "Synthetic internal remarks.",
        }

    def create(self):
        return self.store.create("Analyst", self.data)

    def get(self):
        return self.store.list_cases("Analyst")[0]

    def args(self):
        case = self.get()
        return "Analyst", case["case_id"], case["revision"]

    def events(self, case_id):
        return self.store.related("Analyst", case_id)[2]

    def test_seed_joins_and_normalizes_all_cases_without_importing_contacts(self):
        self.assertEqual(self.store.seed(), 10)
        self.assertEqual(self.store.seed(), 0)
        cases = Store(self.store.path).list_cases("Analyst")
        self.assertEqual(len(cases), 10)
        self.assertEqual({case["details"]["failure_reason"] for case in cases}, set(REASONS))
        for case in cases:
            data = case["details"]
            self.assertTrue(data["customer_name"].startswith("Demo Customer "))
            self.assertTrue(data["email"].endswith("@example.invalid"))
            self.assertFalse(data["customer_contact"])

    def test_create_validates_fields_and_allocates_unique_ids(self):
        with self.assertRaisesRegex(ValueError, "Order Number"):
            self.store.create("Analyst", {**self.data, "order_number": " "})
        with self.assertRaisesRegex(ValueError, "checkbox"):
            self.store.create("Analyst", {**self.data, "customer_confirmed": "false"})
        first = self.create()
        second = self.create()
        self.assertRegex(first, r"^DFC-\d{9}$")
        self.assertNotEqual(first, second)
        self.assertEqual(self.get()["status"], "New")

    def test_audits_edits_and_rejects_stale_revision(self):
        case_id = self.create()
        args = self.args()
        self.store.edit(*args, {**self.data, "failure_reason": REASONS[2]})
        with self.assertRaisesRegex(ValueError, "changed"):
            self.store.edit(*args, self.data)
        with self.assertRaisesRegex(ValueError, "revision"):
            self.store.edit("Analyst", case_id, None, self.data)
        event = next(event for event in self.events(case_id) if event["event"] == "Field Updated")
        self.assertEqual(json.loads(event["detail"]), {
            "field": "Failure Reason", "old": REASONS[0], "new": REASONS[2],
        })

    def test_roles_enforced_in_backend(self):
        case_id = self.create()
        self.assertEqual(self.store.list_cases("Support"), [])
        with self.assertRaises(PermissionError):
            self.store.related("Support", case_id)
        with self.assertRaises(PermissionError):
            self.store.create("Coordinator", self.data)
        case_id = self.store.create("Support", {**self.data, "owner": "Support"})
        with self.assertRaises(PermissionError):
            self.store.save_checklist("Support", case_id, 0, CHECKLIST)

    def test_checklist_blocks_scheduling_until_complete(self):
        case_id = self.create()
        self.store.save_checklist(*self.args(), CHECKLIST[:-1])
        with self.assertRaisesRegex(ValueError, "passed checklist"):
            self.store.schedule(*self.args(), "Coordinator", date.today())
        self.assertEqual(self.store.related("Analyst", case_id)[1], [])
        self.store.save_checklist(*self.args(), CHECKLIST)
        self.assertTrue(eligible(self.get()))
        self.store.schedule(*self.args(), "Coordinator", date.today())
        self.store.finish_reattempt(*self.args(), False)
        self.assertEqual(self.get()["status"], "Pending Courier")
        self.assertEqual(self.store.related("Analyst", case_id)[1][0]["status"], "cancelled")

    def test_acknowledgement_does_not_unblock_damaged_package(self):
        self.data["failure_reason"] = REASONS[5]
        self.create()
        self.store.save_checklist(*self.args(), CHECKLIST)
        self.assertEqual(blockers(self.get()), ["photo"])
        self.store.acknowledge(*self.args(), "photo")
        self.assertFalse(eligible(self.get()))
        self.store.edit(*self.args(), {**self.data, "photo_available": True})
        self.assertTrue(eligible(self.get()))
        self.assertEqual(self.get()["acknowledged"], [])

    def test_reattempt_limit_return_and_close_rules(self):
        self.create()
        for status in ("Reattempt Scheduled", "Returned to Warehouse", "Closed"):
            with self.assertRaises(ValueError):
                self.store.transition(*self.args(), status)
        self.store.save_checklist(*self.args(), CHECKLIST)
        for _ in range(2):
            self.store.schedule(*self.args(), "Coordinator", date.today())
            self.store.finish_reattempt(*self.args(), True)
        self.assertIn("limit", blockers(self.get()))
        with self.assertRaises(ValueError):
            self.store.schedule(*self.args(), "Coordinator", date.today())
        self.store.transition(*self.args(), "Returned to Warehouse")
        self.store.transition(*self.args(), "Closed")
        with self.assertRaisesRegex(ValueError, "read-only"):
            self.store.edit(*self.args(), self.data)

    def test_follow_up_resolution_and_append_only_audit(self):
        case_id = self.create()
        self.store.add_task(*self.args(), "Verify synthetic address", "High", "Support", date.today(), ACTIONS[2])
        task = self.store.related("Analyst", case_id)[0][0]
        with self.assertRaisesRegex(ValueError, "resolution note"):
            self.store.complete_task(*self.args(), task["id"], " ")
        self.store.complete_task(*self.args(), task["id"], "Verified.")
        with self.store.transaction(write=True) as con:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                con.execute("DELETE FROM audit")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                con.execute("UPDATE audit SET event = 'altered'")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                con.execute("INSERT OR REPLACE INTO audit SELECT * FROM audit WHERE id = 1")

    def test_return_reason_prevents_reattempt_even_after_checklist_passes(self):
        self.data["failure_reason"] = REASONS[7]
        self.create()
        self.store.save_checklist(*self.args(), CHECKLIST)
        self.assertFalse(eligible(self.get()))
        with self.assertRaisesRegex(ValueError, "eligible case"):
            self.store.schedule(*self.args(), "Coordinator", date.today())
        self.store.transition(*self.args(), "Returned to Warehouse")

    @patch.dict(os.environ, {"DELIVERY_OLLAMA_MODEL": ""})
    def test_customer_draft_excludes_internal_fields_and_saves_only_after_review(self):
        case_id = self.create()
        event_count = len(self.events(case_id))
        draft = generate(self.get(), "customer")
        self.assertEqual(draft.source, "Offline template")
        self.assertIn("ORDER-DEMO", draft.text)
        for private in (case_id, self.data["courier_remarks"], self.data["email"], self.data["delivery_address"]):
            self.assertNotIn(private, draft.text)
        self.assertEqual(len(self.events(case_id)), event_count)
        self.store.save_draft(*self.args(), draft, "Edited synthetic message.")
        self.assertEqual(self.events(case_id)[0]["event"], "Customer Message Saved")
        self.assertEqual(json.loads(self.events(case_id)[0]["detail"])["text"], "Edited synthetic message.")

    @patch.dict(os.environ, {"DELIVERY_OLLAMA_MODEL": "test-model"})
    def test_model_success_and_fallback(self):
        self.create()
        with patch("backend.drafts.HTTPConnection") as factory:
            connection = factory.return_value
            response = connection.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"response": "Reviewed wording"}'
            draft = generate(self.get(), "customer")
            self.assertEqual(draft.source, "Local model")
            factory.assert_called_once_with("127.0.0.1", 11434, timeout=9)
            method, path, body, _ = connection.request.call_args.args
            self.assertEqual((method, path), ("POST", "/api/generate"))
            self.assertNotIn(self.data["courier_remarks"], json.loads(body)["prompt"])
            connection.request.side_effect = TimeoutError
            fallback = generate(self.get(), "summary")
        self.assertEqual(fallback.source, "Offline template (model unavailable)")
        self.assertIn("Checklist Status", fallback.text)

    @patch.dict(os.environ, {"DELIVERY_OLLAMA_MODEL": "example:cloud"})
    def test_cloud_model_name_uses_template(self):
        self.create()
        with patch("backend.drafts.HTTPConnection") as factory:
            self.assertIn("Offline template", generate(self.get(), "summary").source)
        factory.assert_not_called()
