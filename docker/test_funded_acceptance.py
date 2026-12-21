"""Offline tests for funded assertions only; never proof of wallet/payment execution."""
import copy
import hashlib
import io
import urllib.error
import unittest
from decimal import Decimal

import funded_acceptance as lab


def address(version=111):
    payload = bytes([version]) + bytes(range(20))
    raw = payload + hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    n = int.from_bytes(raw, "big")
    result = ""
    while n:
        n, r = divmod(n, 58)
        result = lab.ALPHABET[r] + result
    return result


class Tests(unittest.TestCase):
    def setUp(self):
        self.addr = address()
        self.invoice = {"address": self.addr, "path": "stores/S/invoices/I"}
        self.txid = "a" * 64
        self.pm = {
            "paymentMethodId": "TRI-CHAIN", "destination": self.addr,
            "paymentLink": "triangles:" + self.addr + "?amount=1",
            "activated": True, "amount": "1", "due": "0",
            "paymentMethodPaid": "1", "payments": [{"id": self.txid + "#1", "status": "Settled", "value": "1"}]
        }
        self.info = {"status": "Settled"}

    def api(self, path):
        if path.endswith("/payment-methods?onlyAccountedPayments=false"):
            return [self.pm]
        if path == self.invoice["path"]:
            return self.info
        raise AssertionError(path)

    def test_observer_key_is_scoped_and_read_only(self):
        calls = []
        def bootstrap(path, body):
            calls.append((path, body))
            return {"apiKey": "disposable-key", "permissions": body["permissions"]}
        self.assertEqual(lab.create_read_key(bootstrap, "S"), "disposable-key")
        self.assertEqual(calls, [("api-keys", {
            "label": "Disposable funded invoice observer",
            "permissions": ["btcpay.store.canviewinvoices:S"]})])
        with self.assertRaisesRegex(AssertionError, "Unexpected observer permissions"):
            lab.create_read_key(lambda *_: {"apiKey": "key", "permissions": ["unrestricted"]}, "S")

    def test_observer_requests_are_authenticated_gets_and_fail_closed(self):
        calls = []
        def opener(request, timeout):
            calls.append((request, timeout))
            return io.BytesIO(b'{"status":"New"}')
        api = lab.make_invoice_reader("disposable-key", "S", opener)
        self.assertEqual(api("stores/S/invoices/I"), {"status": "New"})
        self.assertEqual(api("stores/S/invoices/I/payment-methods?onlyAccountedPayments=false"),
                         {"status": "New"})
        for req, timeout in calls:
            self.assertEqual(req.get_method(), "GET")
            self.assertEqual(req.get_header("Authorization"), "token disposable-key")
            self.assertIsNone(req.data)
            self.assertEqual(timeout, 15)
            self.assertTrue(req.full_url.startswith("http://btcpay:8080/api/v1/stores/S/invoices/"))
        for path in ("stores/T/invoices/I", "stores/S/invoices/I/status", "stores/S/invoices/../I"):
            with self.assertRaises(AssertionError):
                api(path)
        self.assertEqual(len(calls), 2)
        def unauthorized(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)
        with self.assertRaises(urllib.error.HTTPError):
            lab.make_invoice_reader("bad-key", "S", unauthorized)("stores/S/invoices/I")

    def test_testnet_checksum(self):
        self.assertTrue(lab.testnet_address(self.addr))
        self.assertFalse(lab.testnet_address(address(65)))
        self.assertFalse(lab.testnet_address(address(196)))
        self.assertFalse(lab.testnet_address(self.addr[:-1] + ("1" if self.addr[-1] != "1" else "2")))
        self.assertFalse(lab.testnet_address("m" + "0" * 29))

    def test_settled_exact(self):
        lab.check_state(self.api, self.invoice, Decimal(1), "Settled", [self.txid])

    def test_partial_status_allowed(self):
        self.pm.update(due="0.6", paymentMethodPaid="0.4")
        self.pm["payments"][0]["value"] = "0.4"
        for v in ({"status": "Processing"}, {"status": "New", "additionalStatus": "PaidPartial"}):
            self.info = v
            lab.check_state(self.api, self.invoice, Decimal("0.4"), "Partial", [self.txid])
        self.info = {"status": "New"}
        with self.assertRaisesRegex(AssertionError, "partially paid"):
            lab.check_state(self.api, self.invoice, Decimal("0.4"), "Partial", [self.txid])

    def test_duplicate_or_other_tx_fails(self):
        self.pm["payments"].append(copy.copy(self.pm["payments"][0]))
        with self.assertRaisesRegex(AssertionError, "payment row count"):
            lab.check_state(self.api, self.invoice, Decimal(1), "Settled", [self.txid])
        self.pm["payments"].pop()
        self.pm["payments"][0]["id"] = ("b" * 64) + "#1"
        with self.assertRaisesRegex(AssertionError, "Wrong payment transaction"):
            lab.check_state(self.api, self.invoice, Decimal(1), "Settled", [self.txid])

    def test_mainnet_or_tampered_checkout_fails(self):
        self.invoice["address"] = address(65)
        self.pm.update(destination=self.invoice["address"],
                       paymentLink="triangles:" + self.invoice["address"])
        with self.assertRaisesRegex(AssertionError, "Non-testnet"):
            lab.check_state(self.api, self.invoice, Decimal(1), "Settled", [self.txid])

    def test_unconfirmed_cannot_settle(self):
        self.pm["payments"][0]["status"] = "Processing"
        with self.assertRaisesRegex(AssertionError, "not settled"):
            lab.check_state(self.api, self.invoice, Decimal(1), "Settled", [self.txid])

    def test_pending_payment_cannot_settle(self):
        self.info["status"] = "New"
        self.pm["payments"].clear()
        lab.check_unconfirmed(self.api, self.invoice, self.txid)
        self.pm["payments"] = [{"id": self.txid + "#1", "status": "Processing", "value": "1"}]
        lab.check_unconfirmed(self.api, self.invoice, self.txid)
        self.pm["payments"][0]["status"] = "Settled"
        with self.assertRaisesRegex(AssertionError, "not processing"):
            lab.check_unconfirmed(self.api, self.invoice, self.txid)

    def test_reorg_requires_audit_row_and_retraction(self):
        with self.assertRaisesRegex(AssertionError, "left invoice settled"):
            lab.check_retracted(self.api, self.invoice, self.txid)
        self.info["status"] = "Processing"
        for state in ("Processing", "Invalid"):
            self.pm["payments"][0]["status"] = state
            lab.check_retracted(self.api, self.invoice, self.txid)
        self.pm["payments"].clear()
        with self.assertRaisesRegex(AssertionError, "audit history"):
            lab.check_retracted(self.api, self.invoice, self.txid)

    def test_outage_unpaid(self):
        self.pm.update(due="1", paymentMethodPaid="0", payments=[])
        self.info["status"] = "New"
        lab.check_state(self.api, self.invoice, Decimal(0), "New", [])

if __name__ == "__main__":
    unittest.main()
