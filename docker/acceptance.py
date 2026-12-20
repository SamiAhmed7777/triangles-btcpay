"""Real-node checkout smoke only; no mining, spending, or external peers."""
import base64
import json
import secrets
import sys
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

state = Path("/state/state.json")
user = "fixture@example.com"
mode = sys.argv[1]
saved = json.loads(state.read_text()) if state.exists() else {"password": secrets.token_urlsafe(24) + "Aa1!"}

def api(path, body=None, method=None):
    headers = {"Content-Type": "application/json"}
    if path != "users":
        token = base64.b64encode((user + ":" + saved["password"]).encode()).decode()
        headers["Authorization"] = "Basic " + token
    req = urllib.request.Request("http://btcpay:8080/api/v1/" + path,
        None if body is None else json.dumps(body).encode(), headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.loads(response.read() or b"null", parse_float=Decimal)

def poll():
    for _ in range(90):
        try:
            with urllib.request.urlopen("http://btcpay:8080/", timeout=3) as r:
                if r.status == 200:
                    return
        except OSError:
            time.sleep(2)
    raise RuntimeError("BTCPay did not respond")

def create(store):
    root = "stores/" + store
    invoice = api(root + "/invoices", {"amount": "13.50", "currency": "USD"})
    path = root + "/invoices/" + invoice["id"]
    pm = next(p for p in api(path + "/payment-methods") if p["paymentMethodId"] == "TRI-CHAIN")
    address = pm["destination"]
    assert address[0] == "T" and 26 <= len(address) <= 35, "Expected classic TRI address"
    assert pm["paymentLink"].startswith("triangles:" + address)
    assert Decimal(str(pm["amount"])) == Decimal("270")
    assert api(path)["status"] == "New"
    return {"path": path, "address": address}

poll()
if mode == "create":
    api("users", {"email": user, "password": saved["password"], "isAdministrator": True})
    saved["invoices"] = []
    saved["stores"] = []
    for name in ("TRI lab A", "TRI lab B"):
        store = api("stores", {"name": name, "defaultCurrency": "USD"})["id"]
        saved["stores"].append(store)
        api("stores/" + store + "/payment-methods/TRI-CHAIN",
            {"enabled": True, "config": {"invoiceSettledConfirmationThreshold": 1}}, "PUT")
        # Allow the real wallet-backed address pool to fill.
        time.sleep(20)
        saved["invoices"].append(create(store))
        saved["invoices"].append(create(store))
    addresses = [i["address"] for i in saved["invoices"]]
    assert len(set(addresses)) == 4, "Duplicate destination"
    state.write_text(json.dumps(saved))
    Path("/state/addresses.txt").write_text("\n".join(addresses) + "\n")
    print("PASS: four real wallet destinations, two stores, correct checkout links.")
elif mode == "verify":
    for invoice in saved["invoices"]:
        path = invoice["path"]
        pm = next(p for p in api(path + "/payment-methods") if p["paymentMethodId"] == "TRI-CHAIN")
        assert pm["destination"] == invoice["address"]
        assert api(path)["status"] == "New"
    previous = {i["address"] for i in saved["invoices"]}
    for store in saved["stores"]:
        item = create(store)
        assert item["address"] not in previous
        previous.add(item["address"])
    print("PASS: persisted invoices and fresh reservations after restart/upgrade.")
else:
    raise SystemExit("Unknown check")
