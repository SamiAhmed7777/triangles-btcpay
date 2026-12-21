"""Offline tests of the isolated acceptance assertions; no service or network."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import acceptance as lab


def address(n):
    return "T" + str(n).zfill(29)


class FakeAPI:
    def __init__(self):
        self.entries = {}
        self.counter = 0
        self.forced_address = None
        self.requests = []

    def __call__(self, path, body=None, method=None):
        self.requests.append(path)
        suffix = "/payment-methods?onlyAccountedPayments=false"
        if path.endswith("/invoices") and body is not None:
            self.counter += 1
            ident = str(self.counter)
            addr = self.forced_address or address(self.counter)
            self.entries[path + "/" + ident] = {
                "status": "New",
                "pm": {
                    "paymentMethodId": "TRI-CHAIN", "destination": addr,
                    "activated": True, "amount": "270", "due": "270",
                    "paymentMethodPaid": "0", "payments": [],
                    "paymentLink": "triangles:" + addr + "?amount=270"
                }
            }
            return {"id": ident}
        if path.endswith(suffix):
            return [self.entries[path[:-len(suffix)]]["pm"]]
        return {"status": self.entries[path]["status"]}


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.saved = {"password": "fixture", "stores": ["A", "B"], "invoices": []}
        for store in self.saved["stores"]:
            self.saved["invoices"].extend([lab.create(self.api, store), lab.create(self.api, store)])
        self.first_path = self.saved["invoices"][0]["path"]
        self.first_pm = self.api.entries[self.first_path]["pm"]

    def test_reservations_accumulate_across_phases(self):
        for count in (6, 8, 10):
            lab.reserve_more(self.api, self.saved)
            self.assertEqual(len(lab.check_ledger(self.api, self.saved)), count)
            self.assertEqual(len(self.saved["invoices"]), count)

    def test_rejects_duplicate_from_any_earlier_phase(self):
        lab.reserve_more(self.api, self.saved)
        self.api.forced_address = self.saved["invoices"][-1]["address"]
        before = copy.deepcopy(self.saved)
        with self.assertRaisesRegex(AssertionError, "Duplicate destination"):
            lab.reserve_more(self.api, self.saved)
        self.assertEqual(self.saved, before)

    def test_rejects_changed_destination(self):
        self.first_pm.update(destination=address(99), paymentLink="triangles:" + address(99))
        with self.assertRaisesRegex(AssertionError, "reserved address changed"):
            lab.check_ledger(self.api, self.saved)

    def test_rejects_invalid_checkout_destination_prefix(self):
        self.first_pm["paymentLink"] = "triangles:" + self.first_pm["destination"] + "X"
        with self.assertRaisesRegex(AssertionError, "checkout destination"):
            lab.check_ledger(self.api, self.saved)

    def test_rejects_payment_even_if_unaccounted(self):
        self.first_pm["payments"] = [{"id": "fake", "status": "Invalid"}]
        with self.assertRaisesRegex(AssertionError, "Unexpected payment rows"):
            lab.check_ledger(self.api, self.saved)
        self.assertIn(self.first_path + "/payment-methods?onlyAccountedPayments=false", self.api.requests)

    def test_rejects_changed_due_or_paid(self):
        for key, value in (("due", "269"), ("paymentMethodPaid", "1")):
            original = self.first_pm[key]
            self.first_pm[key] = value
            with self.assertRaises(AssertionError):
                lab.check_ledger(self.api, self.saved)
            self.first_pm[key] = original

    def test_rejects_status_change(self):
        self.api.entries[self.first_path]["status"] = "Settled"
        with self.assertRaisesRegex(AssertionError, "invoice status changed"):
            lab.check_ledger(self.api, self.saved)

    def test_outage_observes_all_existing_invoices_three_times(self):
        self.api.requests.clear()
        sleeps = []
        lab.outage(self.api, self.saved, sleep=sleeps.append)
        self.assertEqual(sleeps, [15, 15])
        for invoice in self.saved["invoices"]:
            self.assertEqual(self.api.requests.count(invoice["path"]), 3)
        self.assertEqual(len(self.saved["invoices"]), 4)

    def test_outage_fails_if_state_changes_mid_outage(self):
        def mark_paid(_):
            self.api.entries[self.first_path]["status"] = "Settled"
        with self.assertRaisesRegex(AssertionError, "status changed"):
            lab.outage(self.api, self.saved, sleep=mark_paid)

    def test_state_writes_complete_ledger(self):
        lab.reserve_more(self.api, self.saved)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            lab.write_ledger(self.saved, root)
            self.assertEqual(json.loads((root / "state.json").read_text()), self.saved)
            self.assertEqual((root / "addresses.txt").read_text().splitlines(),
                             [x["address"] for x in self.saved["invoices"]])
            self.assertEqual((root / "state.json").stat().st_mode & 0o777, 0o600)
            self.assertFalse((root / "state.json.tmp").exists())

    def test_rejects_missing_or_duplicate_store_evidence(self):
        self.saved["stores"][1] = self.saved["stores"][0]
        with self.assertRaisesRegex(AssertionError, "distinct store IDs"):
            lab.check_ledger(self.api, self.saved)


if __name__ == "__main__":
    unittest.main()
