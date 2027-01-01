"""How the chain stores what belongs to accounts: the keys, the numbers and lists, and how an account is written."""

from __future__ import annotations

import hashlib
import struct

from auditor.chain import Ask, _compact, _identity, _values, twox

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def key_of(name: str, *parts: bytes) -> str:
    return "0x" + (twox(b"SubtensorModule", 2) + twox(name.encode(), 2) + b"".join(parts)).hex()


def hashed(account: bytes) -> bytes:
    """An account as it stands in a key that is found by its hash."""
    return hashlib.blake2b(account, digest_size=16).digest() + account


def u16(number: int) -> bytes:
    return struct.pack("<H", number)


def number_in(data: bytes | None, size: int, default: int = 0) -> int:
    if data is None:
        return default
    if len(data) != size:
        raise ValueError("another length than that number has")
    return int.from_bytes(data, "little")


def list_in(data: bytes | None, kind: str) -> list[tuple]:
    if data is None:
        return []
    count, at = _compact(data, 0)
    one = struct.Struct("<" + kind)
    if len(data) != at + count * one.size:
        raise ValueError("another length than that list has")
    return list(one.iter_unpack(data[at:]))


def address(account: bytes) -> str:
    """An account as everybody writes it (SS58, for any Substrate chain)."""
    raw = b"\x2a" + account
    raw += hashlib.blake2b(b"SS58PRE" + raw).digest()[:2]
    left, text = int.from_bytes(raw, "big"), ""
    while left:
        left, digit = divmod(left, 58)
        text = _B58[digit] + text
    return text


def account_in(text: str) -> bytes:
    """The account behind an address; ValueError if it is none."""
    number = 0
    for one in text:
        number = number * 58 + _B58.index(one)
    raw = number.to_bytes(35, "big") if number < 1 << 280 else b""
    if raw[:1] != b"\x2a" or hashlib.blake2b(b"SS58PRE" + raw[:33]).digest()[:2] != raw[33:]:
        raise ValueError("not the address of an account")
    return raw[1:33]


def names_of(ask: Ask, accounts: set[bytes], at: str) -> dict[str, str]:
    keys = {account: key_of("IdentitiesV2", hashed(account)) for account in accounts}
    found = _values(ask, list(keys.values()), at)
    return {address(account): _identity(found[key])[0] for account, key in keys.items()}
