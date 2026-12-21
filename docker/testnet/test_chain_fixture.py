import json
import os
import struct
import time
import unittest
from unittest.mock import patch
from run_funded import Lab, rpc_payload

from chain_fixture import (Block, FixtureMiner, GENESIS, GENESIS_MERKLE, GENESIS_TIME,
                           BITS, MAGIC, Tip, compact, coinbase, genesis_header, header,
                           merkle, pubkey_script, sha256d)


def address(version, data):
    value = bytes([version]) + data
    number = int.from_bytes(value + sha256d(value)[:4], "big")
    out = ""
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    while number:
        number, i = divmod(number, 58)
        out = alphabet[i] + out
    return out


class WireFixtureTests(unittest.TestCase):
    def test_genesis_header(self):
        h = genesis_header()
        self.assertEqual(len(h), 80)
        self.assertEqual(h[:4], b"\x01\x00\x00\x00")
        self.assertEqual(h[4:36], b"\x00" * 32)
        self.assertEqual(h[36:68][::-1].hex(), GENESIS_MERKLE)
        self.assertEqual(struct.unpack("<III", h[-12:]), (GENESIS_TIME, BITS, 43))

    def test_compact_size_boundaries(self):
        self.assertEqual(compact(252), b"\xfc")
        self.assertEqual(compact(253), b"\xfd\xfd\x00")
        self.assertEqual(compact(65536), b"\xfe\x00\x00\x01\x00")
        with self.assertRaises(ValueError):
            compact(-1)

    def test_native_p2pkh_versions_and_checksums(self):
        payload = bytes(range(20))
        for network, version in (("main", 65), ("test", 111)):
            a = address(version, payload)
            self.assertEqual(pubkey_script(a, network), b"\x76\xa9\x14" + payload + b"\x88\xac")
            with self.assertRaises(AssertionError):
                pubkey_script(a, "test" if network == "main" else "main")
            with self.assertRaises(AssertionError):
                pubkey_script(a[:-1] + ("1" if a[-1] != "1" else "2"), network)

    def test_coinbase_wire_and_reward(self):
        script = pubkey_script(address(65, b"\x11" * 20), "main")
        tx = coinbase(1, GENESIS_TIME + 120, script, 1)
        self.assertEqual(struct.unpack("<II", tx[:8]), (1, GENESIS_TIME + 120))
        self.assertEqual(tx[8], 1)
        self.assertEqual(tx[9:41], bytes(32))
        self.assertEqual(tx[41:45], b"\xff" * 4)
        script_len = tx[45]
        offset = 46 + script_len
        self.assertEqual(tx[offset:offset+4], b"\xff" * 4)
        self.assertEqual(tx[offset+4], 1)
        self.assertEqual(struct.unpack_from("<q", tx, offset+5)[0], 1_000_000)
        self.assertEqual(tx[offset+13], 25)
        self.assertEqual(tx[offset+14:offset+39], script)
        self.assertEqual(tx[-4:], b"\x00" * 4)
        self.assertNotEqual(tx, coinbase(1, GENESIS_TIME + 120, script, 2))
        with self.assertRaises(AssertionError):
            coinbase(65, GENESIS_TIME, script, 0)

    def test_merkle_odd_leaf_duplicates(self):
        a, b, c = (sha256d(bytes([n])) for n in (1, 2, 3))
        self.assertEqual(merkle([b"\x01", b"\x02", b"\x03"]),
                         sha256d(sha256d(a+b)+sha256d(c+c)))
        self.assertEqual(merkle([b"\x01"]), a)

    def test_record_network_selection(self):
        b = Block(Tip(1, GENESIS, GENESIS_TIME+120), b"fixture", ())
        for network in ("main", "test"):
            self.assertEqual(b.record(network), MAGIC[network] + struct.pack("<I", 7) + b"fixture")

    def test_miner_refuses_bad_native_genesis(self):
        with patch.object(FixtureMiner, "_invoke", return_value="0"*64):
            with self.assertRaisesRegex(AssertionError, "genesis"):
                FixtureMiner("not-a-real-binary", "main")

    def test_miner_builds_wire_with_verified_nonce(self):
        digest = "00" + "01"*31
        with patch.object(FixtureMiner, "_invoke", side_effect=[GENESIS, "7 "+digest, digest]):
            miner = FixtureMiner("fake", "main")
            script = pubkey_script(address(65, b"\x11"*20), "main")
            b = miner.mine(Tip(0, GENESIS, GENESIS_TIME), script, GENESIS_TIME+120, 1)
            self.assertEqual(b.tip.height, 1)
            self.assertEqual(b.tip.hash, digest)
            self.assertEqual(b.raw[:80], header(GENESIS, merkle([coinbase(1, GENESIS_TIME+120, script, 1)]),
                                                GENESIS_TIME+120, 7))
            self.assertEqual(b.raw[80], 1)
            self.assertEqual(b.raw[-1], 0)

    def test_miner_rejects_future_high_or_wrong_difficulty_fixture(self):
        with patch.object(FixtureMiner, "_invoke", return_value=GENESIS):
            miner = FixtureMiner("fake", "main")
            script = pubkey_script(address(65, b"\x11"*20), "main")
            for parent, stamp in ((Tip(64, GENESIS, GENESIS_TIME), GENESIS_TIME+120),
                                  (Tip(0, GENESIS, GENESIS_TIME), GENESIS_TIME+1),
                                  (Tip(0, GENESIS, GENESIS_TIME), int(time.time())+601)):
                with self.subTest(parent=parent.height, stamp=stamp), self.assertRaises(AssertionError):
                    miner.mine(parent, script, stamp, 1)


class TypedRpcTests(unittest.TestCase):
    def test_scientific_notation_like_transaction_hash_retains_string_type(self):
        txid = "6e351c25f9a49c1b85c29c0678cf7597959ab0c9e4ecf9c89bae4e83dca62dd2"
        request = json.loads(rpc_payload("getrawtransaction", [txid, 0], "test-only"))
        self.assertEqual(request["params"], [txid, 0])

    def test_numeric_and_object_values_retain_types(self):
        for method, params in [("sendtoaddress", ["fixture", 0.4]),
                               ("getaddresstxids", [{"addresses": ["fixture"]}])]:
            self.assertEqual(json.loads(rpc_payload(method, params, "test-only"))["params"], params)

    def test_rpc_refuses_noninternal_or_wrong_network(self):
        lab = Lab.__new__(Lab)
        lab.project = "tri-funded-0123456789"
        with patch("run_funded.run", return_value="false"):
            with self.assertRaisesRegex(AssertionError, "not internal"):
                lab.rpc("getblockcount")
        with patch("run_funded.run", side_effect=["true", "wrong_network"]):
            with patch.object(lab, "command", return_value="a" * 64):
                with self.assertRaisesRegex(AssertionError, "not exclusively"):
                    lab.rpc("getblockcount")

    def test_rpc_sends_typed_request_via_private_stdin(self):
        lab = Lab.__new__(Lab)
        lab.project = "tri-funded-0123456789"
        with patch.dict(os.environ, {"TRI_LAB_RPC_PASSWORD": "disposable-secret"}):
            with patch("run_funded.run", side_effect=["true", lab.project + "_lab",
                       '{"id":"tri-funded","error":null,"result":"ok"}']) as mocked:
                with patch.object(lab, "command", return_value="a" * 64):
                    self.assertEqual(lab.rpc("getrawtransaction", "6e351" + "a" * 59, 0), "ok")
                args, kwargs = mocked.call_args
                self.assertIn("container:" + "a" * 64, args[0])
                self.assertNotIn("disposable-secret", " ".join(args[0]))
                self.assertEqual(json.loads(kwargs["data"])["params"], ["6e351" + "a" * 59, 0])


if __name__ == "__main__":
    unittest.main()
