"""Derive a disposable runtime lab from upstream generated TRI configuration.

The real generated TRI daemon wrapper/healthcheck/network and BTCPay image/RPC
configuration are retained. The image is replaced with the source-built local
candidate; both networks are internal and all discovery/listening is disabled.
Stock package installation uses the separately tested lab paths and database.
No generated production volumes or host mounts are ever attached.
"""
import json
import re
import sys
from pathlib import Path

OFFLINE_FLAGS = [
    "-notor=1", "-recovery-mode=1", "-i2p=0", "-nobootstrap=1",
    "-snapshot=0", "-connect=127.0.0.1:1", "-noseedurl=1",
    "-onionseed=0", "-dnsseed=0",
]


def require(condition, message):
    if not condition:
        raise ValueError(message)


FIXTURE_IMAGE = "example.invalid/triangles@sha256:" + "0" * 64


def registry_ref(image):
    return bool(re.fullmatch(r"ghcr\.io/samiahmed7777/triangles-btcpay/trianglesd@sha256:[0-9a-f]{64}", image)) and not image.endswith("0" * 64)


def build_lab(rendered, directory, image, pg_password, registry_image=None):
    daemon = rendered["services"]["trianglesd"]
    host = rendered["services"]["btcpayserver"]
    rpc = rendered["networks"]["tri_rpc"]
    require(daemon["user"] == "10001:10001", "Unexpected daemon user")
    require(not daemon.get("ports") and not daemon.get("network_mode"), "Unexpected host exposure")
    if registry_image is None:
        require(daemon["image"] == FIXTURE_IMAGE, "Expected fixture image selector")
    else:
        require(registry_ref(registry_image), "Expected immutable owner registry image")
        require(daemon["image"] == registry_image == image, "Rendered or runtime registry digest changed")
    require(daemon["environment"]["TRI_NETWORK"] == "mainnet", "Unexpected generated network selection")
    require(daemon["networks"]["tri_rpc"]["ipv4_address"] == "172.30.93.2", "Unexpected daemon RPC IP")
    require("tri-rpc" in daemon["networks"]["tri_rpc"]["aliases"], "Missing RPC alias")
    require(host["networks"]["tri_rpc"]["ipv4_address"] == "172.30.93.3", "Unexpected BTCPay RPC IP")
    require(rpc["internal"] is True, "RPC network not internal")
    require(rpc["ipam"]["config"][0]["subnet"] == "172.30.93.0/29", "Unexpected RPC subnet")
    require(daemon["command"][0] == "trianglesd", "Unexpected daemon entrypoint command")
    for flag in ("-listen=0", "-staking=0", "-addressindex=1", "-txindex=1",
                 "-rpcbind=172.30.93.2", "-rpcallowip=172.30.93.2",
                 "-rpcallowip=172.30.93.3"):
        require(flag in daemon["command"], "Missing generated daemon option: " + flag)
    require(any(v.get("type") == "volume" and v.get("source") == "triangles_datadir"
                and v.get("target") == "/data" for v in daemon["volumes"]), "Missing generated data volume")
    env = host["environment"]
    rpc_env = {k: env[k] for k in ("BTCPAY_TRI_DAEMON_URI", "BTCPAY_TRI_DAEMON_USERNAME",
                                  "BTCPAY_TRI_DAEMON_PASSWORD")}
    require(rpc_env["BTCPAY_TRI_DAEMON_URI"] == "http://tri-rpc:19112/", "Unexpected generated URI")
    require(rpc_env["BTCPAY_TRI_DAEMON_USERNAME"] == "btcpaytri", "Unexpected generated username")
    require(rpc_env["BTCPAY_TRI_DAEMON_PASSWORD"] == daemon["environment"]["TRI_RPC_PASSWORD"],
            "Generated credentials mismatch")
    require(env["BTCPAY_NODEFAULTCHAIN"].lower() == "true", "Generated host enables default chain")
    require(env["BTCPAY_NETWORK"] == "mainnet", "Unexpected generated host network")
    require(host["image"].startswith("btcpayserver/btcpayserver:"), "Unexpected upstream host image")
    require(env["BTCPAY_BIND"] == "0.0.0.0:49392", "Unexpected generated host bind")
    # Copy only explicitly reviewed generated daemon settings; never use an
    # arbitrary generated service, host mount, privileged flag, or public network.
    tri = {k: daemon[k] for k in ("user", "environment", "entrypoint", "healthcheck",
                                  "security_opt", "cap_drop", "stop_grace_period")}
    tri.update(image=image, pull_policy="never", command=daemon["command"] + OFFLINE_FLAGS,
               volumes=["triangles_datadir:/data"],
               networks={"default": {}, "tri_rpc": daemon["networks"]["tri_rpc"]})
    btcpay = {
        "image": host["image"],
        "environment": {
            **rpc_env, "BTCPAY_NODEFAULTCHAIN": env["BTCPAY_NODEFAULTCHAIN"],
            "BTCPAY_NETWORK": env["BTCPAY_NETWORK"], "BTCPAY_BIND": env["BTCPAY_BIND"],
            "BTCPAY_CHAINS": "", "BTCPAY_PLUGINDIR": "/plugins", "BTCPAY_DATADIR": "/datadir",
            "BTCPAY_POSTGRES": "Host=postgres;Port=5432;Database=btcpay;Username=btcpay;Password=" + pg_password,
        },
        "volumes": [f"{directory}/plugins:/plugins", "btcpay_data:/datadir"],
        "networks": {"default": {}, "tri_rpc": host["networks"]["tri_rpc"]},
        "depends_on": {"postgres": {"condition": "service_healthy"},
                       "trianglesd": {"condition": "service_healthy"}},
    }
    postgres = {
        "image": "postgres:16-alpine",
        "environment": {"POSTGRES_USER": "btcpay", "POSTGRES_DB": "btcpay", "POSTGRES_PASSWORD": pg_password},
        "volumes": ["pg_data:/var/lib/postgresql/data"],
        "networks": ["default"],
        "healthcheck": {"test": ["CMD", "pg_isready", "-h", "127.0.0.1", "-U", "btcpay"],
                        "interval": "3s", "timeout": "3s", "retries": 30},
    }
    client = {
        "image": "python:3.12-alpine", "profiles": ["test"], "networks": ["default"],
        "volumes": [f"{directory}/acceptance.py:/acceptance.py:ro", f"{directory}/client:/state"],
        "entrypoint": ["python", "-u", "/acceptance.py"],
    }
    return {
        "services": {"trianglesd": tri, "btcpayserver": btcpay, "postgres": postgres, "client": client},
        "networks": {"default": {"internal": True},
                     "tri_rpc": {"internal": True, "ipam": {"config": [{"subnet": "172.30.93.0/29"}]}}},
        "volumes": {k: {} for k in ("triangles_datadir", "btcpay_data", "pg_data")},
    }


if __name__ == "__main__":
    rendered, destination, image, directory, pg_file, *registry_image = sys.argv[1:]
    if len(registry_image) > 1:
        raise ValueError("Unexpected registry arguments")
    data = build_lab(json.loads(Path(rendered).read_text()), directory, image,
                     Path(pg_file).read_text().strip(), *(registry_image or [None]))
    Path(destination).write_text(json.dumps(data, indent=2))
