"""Real-node checkout and outage smoke; no mining, spending, or external peers."""
import base64
import json
import secrets
import sys
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

STATE_DIR = Path("/state")
USER = "fixture@example.com"
AMOUNT = Decimal("270")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def make_api(password):
    def api(path, body=None, method=None):
        headers = {"Content-Type": "application/json"}
        if path != "users":
            token = base64.b64encode((USER + ":" + password).encode()).decode()
            headers["Authorization"] = "Basic " + token
        req = urllib.request.Request("http://btcpay:8080/api/v1/" + path,
            None if body is None else json.dumps(body).encode(), headers, method=method)
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.loads(response.read() or b"null", parse_float=Decimal)
    return api


def poll():
    for _ in range(90):
        try:
            with urllib.request.urlopen("http://btcpay:8080/", timeout=3) as r:
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError("BTCPay did not respond")


def check_unpaid(api, path, expected_address=None):
    methods = api(path + "/payment-methods?onlyAccountedPayments=false")
    tri = [p for p in methods if p["paymentMethodId"] == "TRI-CHAIN"]
    require(len(tri) == 1, "Expected exactly one TRI payment method")
    pm = tri[0]
    address = pm["destination"]
    require(isinstance(address, str) and address.startswith("T")
            and 26 <= len(address) <= 35, "Expected classic TRI address")
    if expected_address is not None:
        require(address == expected_address, "Previously reserved address changed")
    require(pm["paymentLink"].split("?", 1)[0] == "triangles:" + address,
            "Incorrect checkout destination")
    require(pm["activated"] is True, "TRI payment method inactive")
    require(Decimal(str(pm["amount"])) == AMOUNT, "Unexpected invoice amount")
    require(Decimal(str(pm["due"])) == AMOUNT, "Unpaid invoice balance changed")
    require(Decimal(str(pm["paymentMethodPaid"])) == 0, "Unexpected paid amount")
    require(pm["payments"] == [], "Unexpected payment rows (including unaccounted)")
    require(api(path)["status"] == "New", "Unpaid invoice status changed")
    return {"path": path, "address": address}


def create(api, store):
    root = "stores/" + store
    invoice = api(root + "/invoices", {"amount": "13.50", "currency": "USD"})
    return check_unpaid(api, root + "/invoices/" + invoice["id"])


def check_ledger(api, saved):
    invoices = saved["invoices"]
    require(len(saved["stores"]) == 2 and len(set(saved["stores"])) == 2,
            "Expected two distinct store IDs")
    require(len(invoices) >= 4, "Missing baseline invoices")
    addresses = {i["address"] for i in invoices}
    paths = {i["path"] for i in invoices}
    require(len(addresses) == len(paths) == len(invoices), "Duplicate invoice or address in ledger")
    for store in saved["stores"]:
        require(sum(i["path"].startswith("stores/" + store + "/invoices/") for i in invoices) >= 2,
                "Missing baseline store invoices")
    for invoice in invoices:
        check_unpaid(api, invoice["path"], invoice["address"])
    return addresses


def reserve_more(api, saved):
    previous = check_ledger(api, saved)
    paths = {i["path"] for i in saved["invoices"]}
    new = []
    for store in saved["stores"]:
        item = create(api, store)
        require(item["address"] not in previous, "Duplicate destination across acceptance phases")
        require(item["path"] not in paths, "Duplicate invoice identifier")
        previous.add(item["address"])
        paths.add(item["path"])
        new.append(item)
    saved["invoices"].extend(new)


def write_ledger(saved, directory=STATE_DIR):
    # Write atomically so a later phase cannot silently read a partial ledger.
    state_tmp = directory / "state.json.tmp"
    state_tmp.write_text(json.dumps(saved))
    state_tmp.chmod(0o600)
    state_tmp.replace(directory / "state.json")
    addresses_tmp = directory / "addresses.txt.tmp"
    addresses_tmp.write_text("\n".join(i["address"] for i in saved["invoices"]) + "\n")
    addresses_tmp.replace(directory / "addresses.txt")


def outage(api, saved, sleep=time.sleep):
    # Three observations spanning two 15-second waits cover multiple 10-second
    # listener intervals. No fresh invoice is required while a node is offline:
    # the already-reserved pool may legitimately supply an address.
    for i in range(3):
        check_ledger(api, saved)
        if i < 2:
            sleep(15)


def main(mode):
    state = STATE_DIR / "state.json"
    if mode == "create":
        require(not state.exists(), "Refusing to overwrite an existing acceptance ledger")
        saved = {"password": secrets.token_urlsafe(24) + "Aa1!", "invoices": [], "stores": []}
    elif mode in ("verify", "outage"):
        require(state.exists(), "Missing acceptance ledger")
        saved = json.loads(state.read_text())
    else:
        raise SystemExit("Unknown check")
    api = make_api(saved["password"])
    poll()
    if mode == "create":
        api("users", {"email": USER, "password": saved["password"], "isAdministrator": True})
        for name in ("TRI lab A", "TRI lab B"):
            store = api("stores", {"name": name, "defaultCurrency": "USD"})["id"]
            saved["stores"].append(store)
            api("stores/" + store + "/payment-methods/TRI-CHAIN",
                {"enabled": True, "config": {"invoiceSettledConfirmationThreshold": 1}}, "PUT")
            time.sleep(20)
            saved["invoices"].extend([create(api, store), create(api, store)])
        check_ledger(api, saved)
        write_ledger(saved)
        print("PASS: four real wallet destinations, two stores, correct checkout links.")
    elif mode == "verify":
        reserve_more(api, saved)
        check_ledger(api, saved)
        write_ledger(saved)
        print(f"PASS: {len(saved['invoices'])} cumulative unpaid invoices and distinct reservations.")
    else:
        outage(api, saved)
        print("PASS: existing unpaid invoices and zero payment rows stable during daemon outage.")


if __name__ == "__main__":
    main(sys.argv[1])
