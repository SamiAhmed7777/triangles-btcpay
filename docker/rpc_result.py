"""Strict JSON-string result decoding for the isolated Classic CLI."""
import json
import re
import sys


def decode_hex(stream, kind):
    value = json.load(stream)
    if not isinstance(value, str):
        raise ValueError("Expected a JSON string from triangles-cli")
    if kind == "hash":
        valid = re.fullmatch(r"[0-9a-f]{64}", value)
    elif kind == "transaction":
        valid = re.fullmatch(r"(?:[0-9a-fA-F]{2})+", value)
    else:
        raise ValueError("Unsupported hex type")
    if not valid:
        raise ValueError("Malformed hexadecimal RPC result")
    return value


if __name__ == "__main__":
    print(decode_hex(sys.stdin, sys.argv[1]))
