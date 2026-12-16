"""Offline development model. No RPC, wallet keys, network, or settlement."""
import hashlib
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass

SCALE = 1_000_000
MAX_UNITS = 2_222_222 * SCALE
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

def parse_amount(text):
    if not isinstance(text, str):
        raise ValueError("decimal string required")
    match = re.fullmatch(r"([0-9]{1,7})(?:\.([0-9]{1,6}))?", text)
    if not match:
        raise ValueError("invalid decimal amount")
    amount = int(match[1]) * SCALE + int((match[2] or "").ljust(6, "0"))
    if not 0 < amount <= MAX_UNITS:
        raise ValueError("amount outside range")
    return amount

def valid_mainnet_address(address):
    if not isinstance(address, str) or len(address) != 34 or not address.startswith("T"):
        return False
    value = 0
    for digit in address:
        if digit not in ALPHABET:
            return False
        value = value * 58 + ALPHABET.index(digit)
    if value >= 1 << 200:
        return False
    data = value.to_bytes(25, "big")
    return data[0] == 65 and hashlib.sha256(hashlib.sha256(data[:21]).digest()).digest()[:4] == data[21:]

def initialize(db):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS pool (
            address TEXT PRIMARY KEY,
            invoice TEXT UNIQUE,
            amount INTEGER,
            CHECK ((invoice IS NULL AND amount IS NULL) OR
                   (invoice IS NOT NULL AND amount BETWEEN 1 AND 2222222000000))
        )""")

def preload_fixture(db, address):
    # Offline synthetic address pool; never import actual merchant addresses.
    if not valid_mainnet_address(address):
        raise ValueError("invalid fixture address")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO pool(address) VALUES (?)", (address,))

def reserve(db, invoice, amount):
    if not isinstance(invoice, str) or not invoice or len(invoice) > 128:
        raise ValueError("invalid invoice id")
    units = parse_amount(amount)
    with closing(sqlite3.connect(db, timeout=10)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT address, amount FROM pool WHERE invoice=?", (invoice,)).fetchone()
        if existing:
            if existing[1] != units:
                raise ValueError("invoice amount is immutable")
            return existing[0]
        row = conn.execute("SELECT address FROM pool WHERE invoice IS NULL ORDER BY address LIMIT 1").fetchone()
        if not row:
            raise ValueError("offline fixture pool exhausted")
        conn.execute("UPDATE pool SET invoice=?, amount=? WHERE address=?", (invoice, units, row[0]))
        return row[0]

@dataclass(frozen=True)
class Output:
    # Synthetic, independently normalized chain evidence; NOT raw daemon data.
    txid: str
    index: int
    address: str
    units: int
    height: int | None
    block_hash: str | None
    kind: str = "regular"

def review_evidence(address, amount, tip, canonical_blocks, outputs, required_depth):
    """Pure fixture-only review result, never an authorization to settle."""
    if not valid_mainnet_address(address) or type(amount) is not int or not 0 < amount <= MAX_UNITS:
        raise ValueError("invalid quote")
    if type(tip) is not int or tip < 0 or type(required_depth) is not int or required_depth < 1:
        raise ValueError("invalid chain parameters")
    seen = {}
    confirmed = pending = 0
    for out in outputs:
        if (not isinstance(out.txid, str) or not re.fullmatch("[0-9a-f]{64}", out.txid)
            or type(out.index) is not int or not 0 <= out.index <= 0xffffffff
            or type(out.units) is not int or not 0 < out.units <= MAX_UNITS):
            raise ValueError("invalid output")
        key = (out.txid, out.index)
        if key in seen:
            if seen[key] != out:
                raise ValueError("conflicting observations")
            continue
        seen[key] = out
        if out.address != address or out.kind != "regular":
            continue
        if out.height is None and out.block_hash is None:
            pending += out.units
        elif (type(out.height) is int and 0 <= out.height <= tip
              and isinstance(out.block_hash, str) and re.fullmatch("[0-9a-f]{64}", out.block_hash)):
            # An output on a noncanonical or unknown block does not count.
            if canonical_blocks.get(out.height) != out.block_hash:
                continue
            if tip - out.height + 1 >= required_depth:
                confirmed += out.units
            else:
                pending += out.units
        else:
            raise ValueError("invalid block evidence")
        if confirmed + pending > MAX_UNITS:
            raise ValueError("observations exceed supply bound")
    return {"confirmed_units": confirmed, "pending_units": pending,
            "threshold_met": confirmed >= amount, "settlement": "manual-review-only"}
