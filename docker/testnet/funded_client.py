"""Greenfield assertions inside the isolated BTCPay client container."""
import json
import sys
import time
from decimal import Decimal
from pathlib import Path

import acceptance

STATE = Path("/state/funded.json")
PRICE = Decimal("1")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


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


def check(api, invoice, expected_units, expected_ids, mode):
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
    api = acceptance.make_api(saved["password"])
    acceptance.poll()
    if mode == "setup":
        setup(api, saved)
        return
    _, label, amount, txids = sys.argv[1:]
    invoice = json.loads(STATE.read_text())[label]
    expected_ids = set(txids.split(",")) if txids else set()
    deadline = time.monotonic() + 150
    # Repeated observations for outage/duplicate resilience are intentionally
    # not retried: after the first successful state, a regression must fail.
    while True:
        try:
            status = check(api, invoice, int(amount), expected_ids, mode)
            break
        except AssertionError:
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
