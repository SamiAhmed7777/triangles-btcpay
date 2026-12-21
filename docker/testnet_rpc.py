"""Typed HTTP RPC for the separate disposable testnet acceptance lab.

Avoid Classic CLI's heuristic number parsing of otherwise valid hex hashes.
No host endpoint, external network or credentials in a command argument.
"""
import json
import os
import re
import subprocess
import sys
from decimal import Decimal

HELPER = r"""
import base64, json, sys, urllib.request
request = json.load(sys.stdin)
password = request.pop("password")
auth = base64.b64encode(("fixture:" + password).encode()).decode()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
req = urllib.request.Request("http://127.0.0.1:19112/", json.dumps(request).encode(),
    {"Authorization": "Basic " + auth, "Content-Type": "application/json"})
with opener.open(req, timeout=90) as response:
    reply = json.load(response)
if reply["id"] != "tri-testnet" or reply["error"] is not None:
    raise SystemExit("isolated testnet RPC failed")
print(json.dumps(reply["result"], allow_nan=False))
"""


def typed_params(method, args):
    if method in {"testnetstatus", "getinfo", "getpeerinfo", "getblockcount",
                  "getbalance", "getrawmempool"} and not args:
        return []
    if method in {"testnetgenerate", "testnetfork", "getblockhash"} and len(args) == 1:
        if re.fullmatch(r"[0-9]{1,2}", args[0]) and int(args[0]) <= 64:
            return [int(args[0])]
    if method in {"getrawtransaction", "getblock"} and 1 <= len(args) <= 2:
        if re.fullmatch(r"[0-9a-f]{64}", args[0]):
            if len(args) == 1:
                return [args[0]]
            if method == "getrawtransaction" and args[1] in {"0", "1"}:
                return [args[0], int(args[1])]
    if method == "sendrawtransaction" and len(args) == 1:
        if 0 < len(args[0]) <= 262144 and re.fullmatch(r"(?:[a-fA-F0-9]{2})+", args[0]):
            return args
    if method in {"validateaddress", "sendtoaddress"}:
        if len(args) == (1 if method == "validateaddress" else 2) and re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{26,40}", args[0]):
            if method == "validateaddress":
                return args
            if Decimal(args[1]) in {Decimal("0.4"), Decimal("0.6"), Decimal("1")}:
                return [args[0], float(args[1])]
    raise ValueError("Unexpected disposable testnet RPC method or parameters")


def command(*args, data=None):
    return subprocess.run(args, input=data, stdout=subprocess.PIPE,
                          check=True, timeout=120).stdout


def main(project, container, method, *args):
    if not re.fullmatch(r"tri-funded-[0-9a-f]{10}", project) or not re.fullmatch(r"[0-9a-f]{64}", container):
        raise ValueError("Invalid disposable Compose identity")
    network = project + "_lab"
    if command("docker", "network", "inspect", network, "--format", "{{.Internal}}").strip() != b"true":
        raise ValueError("Non-internal fixture network")
    if command("docker", "inspect", "--format",
               "{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}}", container).decode().strip() != network:
        raise ValueError("Daemon is not exclusively on the fixture network")
    payload = {"id": "tri-testnet", "jsonrpc": "1.0", "method": method,
               "params": typed_params(method, list(args)),
               "password": os.environ["TRI_LAB_RPC_PASSWORD"]}
    result = command("docker", "run", "--rm", "--pull", "never", "-i", "--network",
                     "container:" + container, "--cap-drop", "ALL", "--security-opt",
                     "no-new-privileges:true", "--user", "65534:65534",
                     "--entrypoint", "python", "python:3.12-alpine", "-c", HELPER,
                     data=json.dumps(payload, allow_nan=False).encode())
    sys.stdout.buffer.write(result)


if __name__ == "__main__":
    main(*sys.argv[1:])
