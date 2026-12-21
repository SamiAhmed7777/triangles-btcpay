"""Greenfield assertions for a fresh, testnet-only, funded Docker lab.

The shell harness owns all chain writes. This client never accesses daemon RPC,
accepts arbitrary URLs, or substitutes synthetic payment observations.
"""
import hashlib
import json
import re
import secrets
import sys
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

from acceptance import make_api, poll, require, USER, STATE_DIR

AMOUNT = Decimal("1")
PREFIX = 111
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
NAMES = ("exact", "partial", "outage", "reorg")


def create_read_key(api, store):
    # BTCPay 2.5 permits Basic auth for bootstrap accounts for five minutes.
    # Subsequent observations use a store-scoped, read-only Greenfield API key.
    permission = "btcpay.store.canviewinvoices:" + store
    issued = api("api-keys", {"label": "Disposable funded invoice observer",
                              "permissions": [permission]})
    require(issued.get("permissions") == [permission], "Unexpected observer permissions")
    key = issued.get("apiKey")
    require(isinstance(key, str) and bool(key.strip()), "Missing observer API key")
    return key


def make_invoice_reader(key, store, opener=urllib.request.urlopen):
    def api(path):
        prefix = "stores/" + store + "/invoices/"
        require(path.startswith(prefix), "Observer path outside disposable store")
        suffix = path[len(prefix):]
        require(re.fullmatch(r"[A-Za-z0-9]+(?:/payment-methods\?onlyAccountedPayments=false)?",
                             suffix) is not None, "Unexpected observer path")
        req = urllib.request.Request("http://btcpay:8080/api/v1/" + path,
                                     headers={"Authorization": "token " + key,
                                              "Accept": "application/json"},
                                     method="GET")
        with opener(req, timeout=15) as response:
            return json.loads(response.read() or b"null", parse_float=Decimal)
    return api


def testnet_address(address):
    if not isinstance(address, str) or not 26 <= len(address) <= 35:
        return False
    if any(c not in ALPHABET for c in address):
        return False
    value = 0
    for c in address:
        value = value * 58 + ALPHABET.index(c)
    raw = b"\x00" * (len(address) - len(address.lstrip("1")))
    raw += value.to_bytes((value.bit_length() + 7) // 8, "big")
    return (len(raw) == 25 and raw[0] == PREFIX
            and hashlib.sha256(hashlib.sha256(raw[:-4]).digest()).digest()[:4] == raw[-4:])


def read_payment_method(api, path):
    methods = api(path + "/payment-methods?onlyAccountedPayments=false")
    tri = [p for p in methods if p["paymentMethodId"] == "TRI-CHAIN"]
    require(len(tri) == 1, "Expected exactly one TRI method")
    return tri[0], api(path)


def observe(api, invoice):
    pm, info = read_payment_method(api, invoice["path"])
    require(pm["destination"] == invoice["address"], "Reserved destination changed")
    require(testnet_address(pm["destination"]), "Non-testnet checkout address")
    require(pm["paymentLink"].split("?", 1)[0] == "triangles:" + invoice["address"],
            "Wrong testnet payment link")
    require(pm["activated"] is True, "Testnet payment method inactive")
    require(Decimal(str(pm["amount"])) == AMOUNT, "Wrong total")
    return pm, info


def check_state(api, invoice, expected_paid, expected_state, txids):
    pm, info = observe(api, invoice)
    require(Decimal(str(pm["paymentMethodPaid"])) == expected_paid, "Wrong paid amount")
    require(Decimal(str(pm["due"])) == AMOUNT - expected_paid, "Wrong amount due")
    if expected_state == "Partial":
        require(info["status"] == "Processing" or
                (info["status"] == "New" and info.get("additionalStatus") == "PaidPartial"),
                "Expected partially paid invoice")
    else:
        require(info["status"] == expected_state, "Unexpected invoice status")
    payments = pm["payments"]
    require(len(payments) == len(txids), "Unexpected payment row count")
    if txids:
        ids = [str(p["id"]) for p in payments]
        require(len(ids) == len(set(ids)), "Duplicate payment rows")
        require(sorted(i.split("#")[0] for i in ids) == sorted(txids), "Wrong payment transaction")
        require(all("#" in i and i.split("#")[1].isdigit() for i in ids),
                "Missing output identity")
        require(sum(Decimal(str(p["value"])) for p in payments) == expected_paid,
                "Payment row values do not match paid amount")
        require(all(p["status"] == "Settled" for p in payments),
                "Confirmed payments are not settled")


def check_unconfirmed(api, invoice, txid):
    pm, info = observe(api, invoice)
    require(info["status"] in ("New", "Processing"), "Unmined invoice settled or invalid")
    payments = pm["payments"]
    require(len(payments) <= 1, "Duplicate rows before mining")
    if payments:
        require(str(payments[0]["id"]).split("#")[0] == txid, "Wrong unconfirmed payment")
        require(payments[0]["status"] == "Processing", "Unmined payment not processing")


def check_retracted(api, invoice, txid):
    pm, info = observe(api, invoice)
    require(info["status"] != "Settled", "Reorg left invoice settled")
    payments = pm["payments"]
    require(len(payments) == 1, "Reorg deleted payment audit history or created duplicates")
    require(str(payments[0]["id"]).split("#")[0] == txid, "Wrong retracted transaction")
    require(payments[0]["status"] in ("Processing", "Invalid"),
            "Reorg did not retract confirmed payment")


def wait_for(check, timeout=120, sleep=time.sleep):
    deadline = time.monotonic() + timeout
    last = None
    while True:
        try:
            check()
            return
        except AssertionError as error:
            last = error
        if time.monotonic() >= deadline:
            raise AssertionError(f"Timed out: {last}")
        sleep(3)


def create(api, store):
    path = "stores/" + store + "/invoices"
    inv = api(path, {"amount": "0.05", "currency": "USD",
                     "checkout": {"expirationMinutes": 60, "monitoringMinutes": 120}})
    path += "/" + inv["id"]
    pm, _ = read_payment_method(api, path)
    invoice = {"path": path, "address": pm["destination"]}
    check_state(api, invoice, Decimal(0), "New", [])
    return invoice


def stored_state(directory=STATE_DIR):
    return directory / "funded.json"


def main(argv):
    mode, *args = argv
    state = stored_state()
    if mode == "create":
        require(not state.exists(), "Refusing existing funded ledger")
        password = secrets.token_urlsafe(24) + "Aa1!"
        api = make_api(password)
        poll()
        api("users", {"email": USER, "password": password, "isAdministrator": True})
        store = api("stores", {"name": "TRI funded testnet", "defaultCurrency": "USD"})["id"]
        api("stores/" + store + "/payment-methods/TRI-CHAIN",
            {"enabled": True, "config": {"invoiceSettledConfirmationThreshold": 1}}, "PUT")
        time.sleep(20)
        invoices = {name: create(api, store) for name in NAMES}
        require(len({v["address"] for v in invoices.values()}) == len(NAMES),
                "Duplicate funded destinations")
        key = create_read_key(api, store)
        reader = make_invoice_reader(key, store)
        for invoice in invoices.values():
            check_state(reader, invoice, Decimal(0), "New", [])
        state.touch(mode=0o600, exist_ok=False)
        state.write_text(json.dumps({"apiKey": key, "store": store, "invoices": invoices}))
        print("PASS: four unique, verified testnet P2PKH checkout destinations.")
        return
    saved = json.loads(state.read_text())
    api = make_invoice_reader(saved["apiKey"], saved["store"])
    name, *args = args
    invoice = saved["invoices"][name]
    if mode == "address":
        print(invoice["address"])
        return
    poll()
    if mode in ("wait", "stable"):
        paid, status, *txids = args
        def check():
            check_state(api, invoice, Decimal(paid), status, txids)
        wait_for(check)
        if mode == "stable":
            # Several listener intervals; duplicates or mutations must fail.
            for _ in range(3):
                time.sleep(12)
                check()
        print(f"PASS: {name} {status}; paid {paid} TRI; {len(txids)} payment rows.")
    elif mode == "pending":
        (txid,) = args
        for _ in range(3):
            check_unconfirmed(api, invoice, txid)
            time.sleep(12)
        print("PASS: unmined invoice cannot settle at one-confirmation threshold.")
    elif mode == "retracted":
        (txid,) = args
        wait_for(lambda: check_retracted(api, invoice, txid))
        print("PASS: noncanonical payment no longer settled; audit row retained.")
    else:
        raise SystemExit("Unknown funded acceptance mode")


if __name__ == "__main__":
    main(sys.argv[1:])
