import unittest
from testnet_rpc import typed_params


class TypedRpcTests(unittest.TestCase):
    def test_hex_strings_do_not_become_numbers(self):
        txid = "850e795" + "0" * 57
        self.assertEqual(typed_params("getrawtransaction", [txid, "1"]), [txid, 1])
        self.assertEqual(typed_params("getblock", [txid]), [txid])
        self.assertEqual(typed_params("sendrawtransaction", [txid]), [txid])

    def test_types_and_bounds(self):
        self.assertEqual(typed_params("testnetgenerate", ["20"]), [20])
        self.assertEqual(typed_params("getblockhash", ["23"]), [23])
        for method, args in [("testnetgenerate", ["65"]), ("stop", []),
                             ("getrawtransaction", ["bad"]), ("getblockhash", ["-1"])]:
            with self.subTest(method=method), self.assertRaises(ValueError):
                typed_params(method, args)
