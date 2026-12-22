import copy
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("prepare", Path(__file__).with_name("prepare-runtime-lab.py"))
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


def fixture():
    secret = "a" * 64
    return {
        "services": {
            "trianglesd": {
                "image": "example.invalid/triangles@sha256:" + "0" * 64,
                "container_name": "unsafe-fixed-name", "restart": "unless-stopped",
                "user": "10001:10001",
                "environment": {"TRI_NETWORK": "mainnet", "TRI_RPC_PASSWORD": secret},
                "entrypoint": ["/bin/sh", "-ec", "exec $$@"], "healthcheck": {"test": ["CMD","triangles-cli"]},
                "security_opt": ["no-new-privileges:true"], "cap_drop": ["ALL"], "stop_grace_period": "1m30s",
                "command": ["trianglesd","-listen=0","-staking=0","-addressindex=1","-txindex=1",
                            "-rpcbind=172.30.93.2","-rpcallowip=172.30.93.2","-rpcallowip=172.30.93.3"],
                "volumes": [{"type":"volume","source":"triangles_datadir","target":"/data"}],
                "networks": {"tri_rpc":{"ipv4_address":"172.30.93.2","aliases":["tri-rpc"]},"default":{}},
            },
            "btcpayserver": {
                "image": "btcpayserver/btcpayserver:2.5.1",
                "volumes": [{"type":"bind","source":"/unsafe","target":"/unsafe"}],
                "privileged": True,
                "environment": {"BTCPAY_TRI_DAEMON_URI":"http://tri-rpc:19112/",
                    "BTCPAY_TRI_DAEMON_USERNAME":"btcpaytri","BTCPAY_TRI_DAEMON_PASSWORD":secret,
                    "BTCPAY_NODEFAULTCHAIN":"true","BTCPAY_NETWORK":"mainnet","BTCPAY_BIND":"0.0.0.0:49392"},
                "networks":{"default":{},"tri_rpc":{"ipv4_address":"172.30.93.3"}},
            },
            "unexpected": {"image": "do-not-run.invalid/image"},
        },
        "networks":{"tri_rpc":{"name":"production","internal":True,"ipam":{"config":[{"subnet":"172.30.93.0/29"}]}}},
        "volumes":{"production_wallet":{"external": True}},
    }


class RuntimeLabTests(unittest.TestCase):
    def lab(self, data):
        return prepare.build_lab(data, "/tmp/disposable", "tri-fixture:local", "fixture-pg")

    def test_preserves_generated_wrapper_images_and_credentials(self):
        rendered = fixture()
        lab = self.lab(rendered)
        self.assertEqual(lab["services"]["trianglesd"]["entrypoint"], rendered["services"]["trianglesd"]["entrypoint"])
        self.assertEqual(lab["services"]["trianglesd"]["healthcheck"], rendered["services"]["trianglesd"]["healthcheck"])
        self.assertEqual(lab["services"]["btcpayserver"]["image"], rendered["services"]["btcpayserver"]["image"])
        for key in ("BTCPAY_TRI_DAEMON_URI","BTCPAY_TRI_DAEMON_USERNAME","BTCPAY_TRI_DAEMON_PASSWORD"):
            self.assertEqual(lab["services"]["btcpayserver"]["environment"][key],
                             rendered["services"]["btcpayserver"]["environment"][key])

    def test_isolation_and_no_inherited_host_state(self):
        lab = self.lab(fixture())
        self.assertTrue(all(n["internal"] for n in lab["networks"].values()))
        self.assertEqual(set(lab["services"]), {"trianglesd","btcpayserver","postgres","client"})
        self.assertNotIn("production_wallet", lab["volumes"])
        for service in lab["services"].values():
            for key in ("ports","privileged","container_name","network_mode","restart"):
                self.assertNotIn(key, service)
        tri = lab["services"]["trianglesd"]
        self.assertEqual(tri["image"], "tri-fixture:local")
        self.assertEqual(tri["pull_policy"], "never")
        self.assertTrue(set(prepare.OFFLINE_FLAGS).issubset(tri["command"]))
        self.assertNotIn("/unsafe", str(lab))

    def test_rejects_unexpected_rpc_exposure_or_binding(self):
        for mutation in ("ports", "outside", "host", "uri", "password"):
            rendered = fixture()
            if mutation == "ports":
                rendered["services"]["trianglesd"]["ports"] = ["19112:19112"]
            elif mutation == "outside":
                rendered["networks"]["tri_rpc"]["internal"] = False
            elif mutation == "host":
                rendered["services"]["btcpayserver"]["networks"]["tri_rpc"]["ipv4_address"] = "172.30.93.4"
            elif mutation == "uri":
                rendered["services"]["btcpayserver"]["environment"]["BTCPAY_TRI_DAEMON_URI"] = "http://other.invalid"
            else:
                rendered["services"]["btcpayserver"]["environment"]["BTCPAY_TRI_DAEMON_PASSWORD"] = "b" * 64
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.lab(rendered)

    def test_rejects_real_image_or_non_mainnet_selection(self):
        for key, value in (("image","actual.invalid/triangles@sha256:"+"1"*64),
                           ("environment",{"TRI_NETWORK":"regtest","TRI_RPC_PASSWORD":"a"*64})):
            rendered = fixture()
            rendered["services"]["trianglesd"][key] = value
            with self.assertRaises(ValueError):
                self.lab(rendered)

    def test_registry_digest_preserved_and_mismatch_rejected(self):
        rendered = fixture()
        ref = "ghcr.io/samiahmed7777/triangles-btcpay/trianglesd@sha256:" + "a" * 64
        rendered["services"]["trianglesd"]["image"] = ref
        lab = prepare.build_lab(rendered, "/tmp/disposable", ref, "fixture-pg", ref)
        self.assertEqual(lab["services"]["trianglesd"]["image"], ref)
        self.assertEqual(lab["services"]["trianglesd"]["pull_policy"], "never")
        for bad in ("triangles:latest", ref[:-1] + "b",
                    "ghcr.io/other/trianglesd@sha256:" + "a" * 64):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                prepare.build_lab(rendered, "/tmp/disposable", bad, "fixture-pg", bad)


if __name__ == "__main__":
    unittest.main()
