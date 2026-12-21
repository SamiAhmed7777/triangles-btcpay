"""Greenfield assertions inside the isolated BTCPay client container."""
import json
import os
import sys
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

import acceptance

STATE = Path("/state/funded.json")
KEY = Path("/state/funded-api-key")
PRICE = Decimal("1")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def make_key_api(key):
    # The host grants Basic authentication only during the initial five-minute
    # account bootstrap. Never enable persistent Basic auth or suppress HTTP
    # authentication failures to keep a long-running test alive.
    require(isinstance(key, str) and bool(key.strip()), "missing disposable API key")

    def api(path, body=None, method=None):
        headers = {"Content-Type": "application/json", "Authorization": "token " + key}
        request = urllib.request.Request("http://btcpay:8080/api/v1/" + path,
            None if body is None else json.dumps(body).encode(), headers, method=method)
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read() or b"null", parse_float=Decimal)
    return api


def provision_key(saved):
    require(not KEY.exists() and not STATE.exists(), "funded fixture already initialized")
    stores = saved["stores"]
    require(len(stores) == 2 and len(set(stores)) == 2, "expected two fixture stores")
    permissions = [policy + ":" + store for store in stores for policy in
                   ("btcpay.store.canviewinvoices", "btcpay.store.cancreateinvoice")]
    # Bootstrap exactly once using the new disposable account, not a live user.
    result = acceptance.make_api(saved["password"])("api-keys", {
        "label": "Disposable TRI funded acceptance",
        "permissions": permissions,
        "expiresAt": int(time.time()) + 7200
    })
    key = result["apiKey"]
    require(isinstance(key, str) and bool(key.strip()), "host did not issue API key")
    require(set(result["permissions"]) == set(permissions), "fixture API key permission mismatch")
    fd = os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as file:
        file.write(key)
    return make_key_api(key)


def methods(api, path):
    tri = [p for p in api(path + "/payment-methods?onlyAccountedPayments=false")
           if p["paymentMethodId"] == "TRI-CHAIN"]
    require(len(tri) == 1, "expected TRI payment method")
    return tri[0]


def setup(api, saved):
    require(not STATE.exists(), "funded fixture state already exists")
    invoices = {}
    for label, store in zip(("exact", "partial"), saved["stores"], strict=True):
        root = "stores/" + store
        # The pinned plugin lab rate is USD 0.05 per TRI; only disposable
        # amounts are used, not the 270 TRI checkout-only smoke invoice.
        invoice = api(root + "/invoices", {"amount": "0.05", "currency": "USD"})
        path = root + "/invoices/" + invoice["id"]
        pm = methods(api, path)
        require(Decimal(str(pm["amount"])) == PRICE, "fixture rate/amount changed")
        require(pm["activated"] is True and pm["payments"] == [], "unexpected new invoice state")
        require(Decimal(str(pm["paymentMethodPaid"])) == 0 and api(path)["status"] == "New",
                "new invoice already paid")
        invoices[label] = {"path": path, "address": pm["destination"]}
    require(invoices["exact"]["address"] != invoices["partial"]["address"], "duplicate fixture destination")
    STATE.write_text(json.dumps(invoices))
    print("PASS: prepared two one-TRI invoices in distinct stores.")


def check(api, invoice, expected_units, expected_ids, mode, expected_invalid=frozenset()):
    pm = methods(api, invoice["path"])
    status = api(invoice["path"])["status"]
    require(pm["destination"] == invoice["address"], "destination changed during fixture")
    require(Decimal(str(pm["amount"])) == PRICE, "invoice amount changed")
    paid = Decimal(str(pm["paymentMethodPaid"]))
    rows = pm["payments"]
    accounted = [p for p in rows if p["status"] != "Invalid"]
    ids = {p["id"].split("#", 1)[0] for p in accounted}
    require(paid == Decimal(expected_units) / 1_000_000, f"unexpected paid amount: {paid}; status={status}")
    if mode == "retracted":
        require(status not in ("Settled", "Complete"), "invoice remains settled after orphan")
        require(not accounted, "orphan remains accounted")
        invalid_ids = {p["id"].split("#", 1)[0] for p in rows if p["status"] == "Invalid"}
        require(invalid_ids == expected_ids and len(rows) == len(expected_ids),
                "original payment was not retained exactly once as invalid")
    elif mode == "partial-retracted":
        require(status == "New", "partially paid invoice did not reopen after orphan")
        require(ids == expected_ids and len(accounted) == len(expected_ids),
                "surviving canonical payment not counted exactly once")
        require(all(p["status"] == "Settled" for p in accounted), "surviving payment not confirmed")
        invalid_ids = {p["id"].split("#", 1)[0] for p in rows if p["status"] == "Invalid"}
        require(invalid_ids == expected_invalid and len(rows) == len(expected_ids) + len(expected_invalid),
                "orphan payment row not retained exactly once")
    else:
        require(ids == expected_ids and len(accounted) == len(expected_ids),
                "unexpected or duplicate accounted payment rows")
        require(all(p["status"] == "Settled" for p in accounted), "canonical payment not confirmed")
        require(len(rows) == len(accounted), "unexpected unaccounted or duplicate rows")
        require((status == "Settled") == (expected_units == 1_000_000),
                f"unexpected invoice state: {status}")
    return status


def main():
    mode = sys.argv[1]
    saved = json.loads(Path("/state/state.json").read_text())
    acceptance.poll()
    if mode == "setup":
        setup(provision_key(saved), saved)
        return
    api = make_key_api(KEY.read_text())
    _, label, amount, txids, *invalid = sys.argv[1:]
    require(len(invalid) == (1 if mode == "partial-retracted" else 0), "unexpected invalid payment IDs")
    expected_invalid = set(invalid[0].split(",")) if invalid else set()
    invoice = json.loads(STATE.read_text())[label]
    expected_ids = set(txids.split(",")) if txids else set()
    deadline = time.monotonic() + 150
    # Repeated observations for outage/duplicate resilience are intentionally
    # not retried: after the first successful state, a regression must fail.
    last_failure = None
    while True:
        try:
            status = check(api, invoice, int(amount), expected_ids, mode, expected_invalid)
            break
        except AssertionError as error:
            # Preserve the first state mismatch (and subsequent changes) in the
            # logs rather than losing the cause to a later infrastructure error.
            if str(error) != last_failure:
                last_failure = str(error)
                print(f"WAIT: {label} {mode}: {last_failure}", flush=True)
            if time.monotonic() >= deadline:
                raise
            time.sleep(3)
    if mode == "stable":
        for _ in range(2):
            time.sleep(15)
            check(api, invoice, int(amount), expected_ids, mode)
    print(f"PASS: {label} {mode} paid_units={amount}, invoice_status={status}, tx_count={len(expected_ids)}")


if __name__ == "__main__":
    main()
