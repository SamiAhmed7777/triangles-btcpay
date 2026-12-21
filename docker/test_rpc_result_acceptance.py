"""Regression coverage for JSON-encoded native CLI hex results."""
import io
import json
import unittest

from rpc_result import decode_hex


class RpcResultTests(unittest.TestCase):
    def test_native_hash_result(self):
        value = "0a" * 32
        self.assertEqual(decode_hex(io.StringIO(json.dumps(value) + "\n"), "hash"), value)

    def test_raw_transaction_result(self):
        value = "01020300abCD"
        self.assertEqual(decode_hex(io.StringIO(json.dumps(value)), "transaction"), value)

    def test_reject_non_string_or_inexact_hash(self):
        for result in [None, {}, ["a" * 64], 123, "", "a" * 63, "g" * 64]:
            with self.subTest(result=result), self.assertRaises(ValueError):
                decode_hex(io.StringIO(json.dumps(result)), "hash")

    def test_reject_invalid_or_trailing_json_and_odd_hex(self):
        for result in ['"abc"', '"00" garbage', 'not-json', '""']:
            with self.subTest(result=result), self.assertRaises(ValueError):
                decode_hex(io.StringIO(result), "transaction")


if __name__ == "__main__":
    unittest.main()
