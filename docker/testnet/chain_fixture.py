"""Bounded genesis-era chain fixture for disposable classic TRI nodes.

The node's unmodified pinned Hash9 primitives are linked into a separate
fixture helper; native node consensus decides whether imported blocks are valid.
No P2P transport or RPC signing is implemented here.
"""
import hashlib
import struct
import subprocess
import time
from dataclasses import dataclass

GENESIS = "7e7a6e4dd5fe895106fca912dfbacaeaf2a89e76c6a588df8ff96e0e18b96021"
GENESIS_MERKLE = "27f77273afc4e7cca700b8564eed9a7cc7ee38e81189a8d57a98bc42f848d51e"
GENESIS_TIME = 1405500418
BITS = 0x2000ffff
LIMIT = 0xffff << (8 * 29)
MAX_HEIGHT = 64
COIN = 1_000_000
MAGIC = {"main": bytes.fromhex("70352205"), "test": bytes.fromhex("6f3e0413")}
MATURITY = {"main": 7, "test": 10}
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def ensure(condition, message):
    if not condition:
        raise AssertionError(message)


def sha256d(data):
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def compact(n):
    if not 0 <= n <= 0xffffffff:
        raise ValueError("fixture CompactSize range")
    if n < 253:
        return bytes([n])
    if n <= 0xffff:
        return b"\xfd" + struct.pack("<H", n)
    return b"\xfe" + struct.pack("<I", n)


def header(prev, root, stamp, nonce=0):
    return struct.pack("<I", 1) + bytes.fromhex(prev)[::-1] + root + struct.pack("<III", stamp, BITS, nonce)


def genesis_header():
    return header("0" * 64, bytes.fromhex(GENESIS_MERKLE)[::-1], GENESIS_TIME, 43)


def merkle(transactions):
    hashes = [sha256d(t) for t in transactions]
    ensure(hashes, "empty fixture block")
    while len(hashes) > 1:
        if len(hashes) % 2:
            hashes.append(hashes[-1])
        hashes = [sha256d(hashes[i] + hashes[i + 1]) for i in range(0, len(hashes), 2)]
    return hashes[0]


def pubkey_script(address, network):
    if not address or any(c not in ALPHABET for c in address):
        raise ValueError("invalid Base58 address")
    value = 0
    for c in address:
        value = 58 * value + ALPHABET.index(c)
    payload = value.to_bytes((value.bit_length() + 7) // 8, "big")
    payload = b"\x00" * (len(address) - len(address.lstrip("1"))) + payload
    ensure(len(payload) == 25 and sha256d(payload[:21])[:4] == payload[21:], "address checksum")
    # Native classic testnet P2PKH is verified separately before use.
    ensure(payload[0] == {"main": 65, "test": 111}[network], "unexpected fixture P2PKH version")
    return b"\x76\xa9\x14" + payload[1:21] + b"\x88\xac"


def coinbase(height, stamp, script, branch):
    ensure(1 <= height <= MAX_HEIGHT, "fixture height limit")
    ensure(len(script) == 25, "fixture P2PKH script")
    label = b"TRI-FIXTURE" + struct.pack("<IH", height, branch)
    signature = bytes([len(label)]) + label
    return (
        struct.pack("<II", 1, stamp) + b"\x01" + b"\x00" * 32 + b"\xff" * 4
        + compact(len(signature)) + signature + b"\xff" * 4
        + b"\x01" + struct.pack("<q", COIN) + compact(len(script)) + script
        + b"\x00" * 4
    )


@dataclass(frozen=True)
class Tip:
    height: int
    hash: str
    stamp: int


@dataclass(frozen=True)
class Block:
    tip: Tip
    raw: bytes
    txids: tuple

    def record(self, network):
        return MAGIC[network] + struct.pack("<I", len(self.raw)) + self.raw


class FixtureMiner:
    def __init__(self, binary, network):
        self.binary = str(binary)
        self.network = network
        ensure(network in MAGIC, "unsupported fixture network")
        actual = self._invoke("hash", genesis_header())
        ensure(actual == GENESIS, "native Hash9 genesis self-test mismatch")

    def _invoke(self, mode, head):
        return subprocess.run([self.binary, mode, head.hex()], check=True, text=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60).stdout.strip()

    def mine(self, parent, script, stamp, branch, transactions=()):
        ensure(0 <= parent.height < MAX_HEIGHT, "fixture height limit")
        ensure(parent.hash == GENESIS if parent.height == 0 else len(parent.hash) == 64,
               "unknown fixture parent")
        ensure(stamp >= parent.stamp + (120 if self.network == "main" else 60),
               "fixture should keep proof difficulty at limit")
        ensure(stamp < int(time.time()) + 600, "fixture timestamp too far in future")
        ensure(len(transactions) <= 8 and all(8 <= len(tx) <= 100_000 for tx in transactions),
               "fixture transaction bound")
        ensure(all(struct.unpack_from("<I", tx, 4)[0] <= stamp for tx in transactions),
               "block predates transaction")
        txs = (coinbase(parent.height + 1, stamp, script, branch), *transactions)
        head = header(parent.hash, merkle(txs), stamp)
        nonce, digest = self._invoke("fixture-nonce", head).split()
        nonce = int(nonce)
        ensure(0 <= nonce < 65536 and len(digest) == 64 and int(digest, 16) <= LIMIT,
               "invalid mined fixture")
        head = head[:76] + struct.pack("<I", nonce)
        ensure(self._invoke("hash", head) == digest, "nonce/header mismatch")
        raw = head + compact(len(txs)) + b"".join(txs) + b"\x00"  # empty PoW block signature
        return Block(Tip(parent.height + 1, digest, stamp), raw,
                     tuple(sha256d(tx)[::-1].hex() for tx in txs))
