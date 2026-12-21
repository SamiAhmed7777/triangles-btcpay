"""Execute real funded and conflicting-fork acceptance on clean isolated Compose data.

Requires the dedicated test script's exact, freshly created project, no host
RPCs, no external peers and no wallet files from outside the harness.
"""
import json
import os
import re
import struct
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

from chain_fixture import (FixtureMiner, GENESIS, GENESIS_TIME, MATURITY, Tip,
                           ensure, pubkey_script, sha256d)


def run(args, *, data=None, timeout=360):
    result = subprocess.run(args, input=data, stdout=subprocess.PIPE, check=True, timeout=timeout)
    return result.stdout.decode().strip()


# Use an explicit JSON-RPC request, never the standalone CLI's heuristic
# argument parser (a valid txid starting "6e351..." can overflow as a number).
# The helper shares only the disposable daemon's verified internal namespace.
RPC_HELPER = r"""
import base64, json, sys, urllib.request
request = json.load(sys.stdin)
password = request.pop("password")
auth = base64.b64encode(("fixture:" + password).encode()).decode()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
rpc = urllib.request.Request("http://127.0.0.1:19112/",
    json.dumps(request).encode(),
    {"Authorization": "Basic " + auth, "Content-Type": "application/json"})
with opener.open(rpc, timeout=90) as response:
    sys.stdout.write(response.read().decode())
"""


def rpc_payload(method, params, password):
    return json.dumps({"jsonrpc": "1.0", "id": "tri-funded",
                       "method": method, "params": list(params),
                       "password": password}, allow_nan=False).encode()


class Lab:
    def __init__(self, project, directory, binary):
        ensure(re.fullmatch(r"tri-funded-[0-9a-f]{10}", project), "refusing a non-fixture Compose project")
        self.project = project
        self.directory = Path(directory)
        self.compose = ["docker", "compose", "-p", project, "-f", "compose.isolated.yml",
                        "-f", "testnet/compose.funded.yml"]
        self.miner = FixtureMiner(binary, "main")
        self.isolation(expected_height=0)
        self.tip = Tip(0, GENESIS, GENESIS_TIME)
        self.mining_address = self.rpc("getnewaddress", "disposable-funding")
        self.owned(self.mining_address)
        self.script = pubkey_script(self.mining_address, "main")
        print("PASS: native Hash9 genesis vector; fresh peerless mainnet-address-compatible fixture.")

    def command(self, *args, data=None, timeout=360):
        return run([*self.compose, *args], data=data, timeout=timeout)

    def rpc(self, method, *params):
        ensure(run(["docker", "network", "inspect", self.project + "_lab",
                    "--format", "{{.Internal}}"]) == "true", "fixture network not internal")
        container = self.command("ps", "--status", "running", "-q", "tri")
        ensure(re.fullmatch(r"[0-9a-f]{64}", container), "expected one running fixture daemon")
        ensure(run(["docker", "inspect", "--format",
                    '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}}',
                    container]) == self.project + "_lab", "daemon not exclusively on the fixture network")
        # The image was already pulled by test-funded.sh. No external networking
        # or daemon credentials on argv; helper is disposable and unprivileged.
        raw = run(["docker", "run", "--rm", "--pull", "never", "-i",
                   "--network", "container:" + container, "--cap-drop", "ALL",
                   "--security-opt", "no-new-privileges:true", "--user", "65534:65534",
                   "--entrypoint", "python", "python:3.12-alpine", "-c", RPC_HELPER],
                  data=rpc_payload(method, params, os.environ["TRI_LAB_RPC_PASSWORD"]), timeout=120)
        reply = json.loads(raw, parse_float=Decimal)
        ensure(reply["id"] == "tri-funded" and reply["error"] is None,
               "fixture RPC failed: " + method)
        return reply["result"]

    def isolation(self, expected_height=None):
        ensure(run(["docker", "network", "inspect", self.project + "_lab",
                    "--format", "{{.Internal}}"]) == "true", "fixture network not internal")
        info = self.rpc("getblockchaininfo")
        ensure(info["chain"] == "main" and info["connections"] == 0 and self.rpc("getpeerinfo") == [],
               "unexpected chain selection or public peers")
        ensure(self.rpc("getblockhash", 0) == GENESIS, "fixture genesis mismatch")
        ensure(0 <= info["blocks"] <= 64, "fixture height bound")
        if expected_height is not None:
            ensure(info["blocks"] == expected_height, f"fixture height {info['blocks']} != {expected_height}")
        return info

    def owned(self, address):
        v = self.rpc("validateaddress", address)
        ensure(v["isvalid"] and v["ismine"], "not a newly created fixture-wallet destination")

    def confirm_tip(self, tip):
        info = self.isolation(expected_height=tip.height)
        ensure(self.rpc("getblockhash", tip.height) == tip.hash and info["bestblockhash"] == tip.hash,
               "native node did not select expected canonical tip")
        self.tip = tip

    def mine_batch(self, parent, count, branch, transactions=(), funded=False):
        blocks = []
        for i in range(count):
            stamp = max(parent.stamp + 120, int(time.time()) - 3600 if funded else int(time.time()) - 5)
            if transactions and i == 0:
                stamp = max(stamp, *(struct.unpack_from("<I", tx, 4)[0] for tx in transactions))
            b = self.miner.mine(parent, self.script, stamp, branch,
                                transactions if i == 0 else ())
            blocks.append(b)
            parent = b.tip
        return blocks

    def import_blocks(self, blocks):
        ensure(blocks and len(blocks) <= 20, "fixture import bound")
        self.isolation()
        records = b"".join(b.record("main") for b in blocks)
        # The native daemon loads this disposable bootstrap file on startup.
        # No production RPC for mining or block submission is added.
        self.command("exec", "-T", "tri", "sh", "-ec",
                     "umask 077; test ! -e /data/bootstrap.dat; cat > /data/bootstrap.dat", data=records)
        self.command("stop", "tri")
        self.command("up", "-d", "--no-deps", "--wait", "--wait-timeout", "240", "tri")
        self.confirm_tip(blocks[-1].tip)
        # Require the imported transaction ids to be present in each native block.
        for b in blocks:
            actual = self.rpc("getblock", b.tip.hash)
            entries = actual["tx"]
            txids = [e["txid"] if isinstance(e, dict) else e for e in entries]
            ensure(tuple(txids) == b.txids, "native block transaction list differs from fixture")
        print(f"PASS: imported {len(blocks)} native blocks; canonical height {self.tip.height}.")

    def restart(self, service):
        self.command("stop", service)
        self.command("up", "-d", "--no-deps", "--wait", "--wait-timeout", "240", service)
        if service == "tri":
            self.confirm_tip(self.tip)

    def client(self, *args):
        out = self.command("run", "--rm", "--no-deps", "funded", *args, timeout=240)
        print(out, flush=True)

    def send(self, address, units):
        self.confirm_tip(self.tip)
        self.owned(address)
        ensure(0 < units <= 1_000_000, "only small fixture payments allowed")
        txid = self.rpc("sendtoaddress", address, units / 1_000_000)
        ensure(isinstance(txid, str) and re.fullmatch(r"[0-9a-f]{64}", txid), "unexpected signed tx id")
        raw = bytes.fromhex(self.rpc("getrawtransaction", txid, 0))
        ensure(sha256d(raw)[::-1].hex() == txid, "native signed transaction hash mismatch")
        return txid, raw

    def included(self, address, txid, block):
        ensure(txid in self.rpc("getaddresstxids", {"addresses": [address]}),
               "native address index missing canonical payment")
        tx = self.rpc("getrawtransaction", txid, 1)
        ensure(tx["blockhash"] == block.tip.hash and tx["confirmations"] >= 1,
               "payment not in the expected confirmed block")

    def assert_absent(self, address, txid):
        ensure(txid not in self.rpc("getaddresstxids", {"addresses": [address]}),
               "orphan txid remains in canonical address index")


def main():
    project, directory, binary = sys.argv[1:]
    lab = Lab(project, directory, binary)
    funding = lab.mine_batch(lab.tip, MATURITY["main"] + 9, 1, funded=True)
    lab.import_blocks(funding)
    lab.restart("tri")  # rescan=1 in the fixture config; native wallet must see mature outputs
    balance = Decimal(str(lab.rpc("getbalance")))
    ensure(balance >= 3, "fixture wallet did not receive enough matured coinbase")
    print(f"PASS: native fixture wallet has {balance} matured disposable TRI.")
    lab.client("setup")
    invoices = json.loads(run(["sudo", "cat", str(Path(directory) / "client/funded.json")]))
    exact = invoices["exact"]["address"]
    partial = invoices["partial"]["address"]
    fork_point = lab.tip
    txid, raw = lab.send(exact, 1_000_000)
    payment_block = lab.mine_batch(fork_point, 1, 2, (raw,))
    lab.import_blocks(payment_block)
    lab.included(exact, txid, payment_block[0])
    lab.client("expect", "exact", "1000000", txid)
    lab.client("stable", "exact", "1000000", txid)
    lab.restart("btcpay")
    lab.client("expect", "exact", "1000000", txid)
    # Paid state may not be erased while the daemon is actually offline.
    lab.command("stop", "tri")
    ensure(not lab.command("ps", "--status", "running", "-q", "tri"), "TRI not stopped")
    lab.client("stable", "exact", "1000000", txid)
    lab.command("up", "-d", "--no-deps", "--wait", "--wait-timeout", "240", "tri")
    lab.confirm_tip(payment_block[0].tip)
    lab.client("expect", "exact", "1000000", txid)
    print("PASS: funded checkout survived BTCPay restart, daemon outage and recovery.")

    # A genuinely stronger competing fork (not a mocked confirmation count
    # or invalidateblock shortcut) excludes the exact invoice transaction.
    alternate = lab.mine_batch(fork_point, 2, 3)
    lab.import_blocks(alternate)
    ensure(lab.rpc("getblockhash", payment_block[0].tip.height) == alternate[0].tip.hash,
           "native fork did not replace confirmed payment block")
    lab.assert_absent(exact, txid)
    lab.client("retracted", "exact", "0", txid)
    lab.restart("btcpay")
    lab.client("retracted", "exact", "0", txid)
    print("PASS: stronger native fork displaced payment; invoice and address index retracted.")

    # Reconfirm the same signed payment in the winning branch, not a second
    # transaction. This proves the listener can reactivate a prior payment row.
    recovered = lab.mine_batch(lab.tip, 1, 4, (raw,))
    lab.import_blocks(recovered)
    lab.included(exact, txid, recovered[0])
    lab.client("expect", "exact", "1000000", txid)
    lab.client("stable", "exact", "1000000", txid)
    print("PASS: orphaned payment reconfirmed exactly once on canonical branch.")

    first, payment1 = lab.send(partial, 400_000)
    mined1 = lab.mine_batch(lab.tip, 1, 5, (payment1,))
    lab.import_blocks(mined1)
    lab.included(partial, first, mined1[0])
    lab.client("expect", "partial", "400000", first)
    second, payment2 = lab.send(partial, 600_000)
    ensure(first != second, "duplicate partial payment txid")
    mined2 = lab.mine_batch(lab.tip, 1, 6, (payment2,))
    lab.import_blocks(mined2)
    lab.included(partial, second, mined2[0])
    lab.client("stable", "partial", "1000000", first + "," + second)
    lab.client("expect", "exact", "1000000", txid)

    # Retract only the second of two confirmed payments. A surviving row must
    # not keep the invoice settled when its remaining confirmed amount is short.
    partial_fork = lab.mine_batch(mined1[0].tip, 2, 7)
    lab.import_blocks(partial_fork)
    ensure(lab.rpc("getblockhash", mined2[0].tip.height) == partial_fork[0].tip.hash,
           "native fork did not replace second partial payment block")
    lab.included(partial, first, mined1[0])
    lab.assert_absent(partial, second)
    lab.client("partial-retracted", "partial", "400000", first, second)
    lab.client("expect", "exact", "1000000", txid)
    lab.restart("btcpay")
    lab.client("partial-retracted", "partial", "400000", first, second)
    partial_recovered = lab.mine_batch(lab.tip, 1, 8, (payment2,))
    lab.import_blocks(partial_recovered)
    lab.included(partial, second, partial_recovered[0])
    lab.client("stable", "partial", "1000000", first + "," + second)
    lab.client("expect", "exact", "1000000", txid)
    print("PASS: second partial payment orphaned and reconfirmed exactly once; unrelated paid invoice unchanged.")
    print("PASS: exact, partial, duplicate detection, funded outage/restart, native reorg and recovery.")


if __name__ == "__main__":
    main()
