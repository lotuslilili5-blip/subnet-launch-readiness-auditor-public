"""Does everything the chain has come out the same? All storage items, constants and types.

    python3 raw.py [--network NAME|ADDRESS] [--entries N] [--out FILE]

Code written for bittensor 10 can read anything on the chain by its name (`query_module`,
`query_map`, `query_constant`). So all of it is read with both SDKs, at one block: every constant,
and every storage item with all its entries, by the first keys, and by a key that nobody uses.
The last blocks with signed extrinsics in them are read as well, whole.

A small chain does not hold every kind of value. So for each type that it can store, hand out or
take in a call, a few random values are made as well, and decoded with the client of either SDK.

It only reads, and needs no wallet, so it can ask the main network too, where some maps have a
million entries: `--network finney --entries 2` reads the first two of each.
Exit 0: all the same, but for what is known, 1: something differs.
"""

from __future__ import annotations

import json
import math
import random
import re
import sys
import tempfile
from collections.abc import Iterator
from functools import partialmethod
from pathlib import Path

from common import ADAPTER, DIFFERENT, KNOWN, LOST, ROOT, SAME, SIDES, Child, Row
from common import arguments, finish, give, interpreters, load

VALUES, BLOCKS = 8, 20  # how many random values of each type, and how many whole blocks
SEED = 11
TEXTS = ("", "hello", "0x", "0x41", "0xzz", "0xdeadbeef", "a b\n", "123", "\u2713", "null")
KNOWN_ITEMS = {
    "Ethereum.BlockHash": "the key is a number of 256 bits, which bittensor 11.3 takes only as a list of four "
    "numbers of 64 bits",
}

# ---- One process per SDK: `raw.py list NETWORK` and `raw.py read SIDE NETWORK QUESTIONS`


async def chain_has(network: str) -> dict:
    """The names of all storage items and constants of the chain, its types, and some blocks."""
    rpc = await load("v11").AsyncSubtensor(network)._chain.open()
    block = await rpc.finalized_block_number()
    blocks = []
    for number in range(block, max(block - 200, 0), -1):
        extrinsics = (await rpc.get_block(number, None))["extrinsics"]
        if any(one and one.get("address") for one in extrinsics):
            blocks.append(number)
        if len(blocks) == BLOCKS:
            break
    codec = await rpc.raw._runtimes.codec_at(await rpc.block_hash(block))
    pallets = codec.metadata_ir().pallets
    items = {}
    for pallet in pallets:
        for item in pallet.storage or ():
            entry = codec.storage_entry(pallet.name, item.name)
            items[f"{pallet.name}.{item.name}"] = [*entry.param_types, entry.value_type]
    types = codec.registry_types()
    calls = [
        f"scale_info::{one['id']}" for one in types if one["type"].get("path", [""])[-1] == "RuntimeCall"
    ]
    asked = [one["output"] for api in codec.runtime_api_map.values() for one in api.values()]
    found = {
        "block": block,
        "blocks": blocks,
        "constants": [f"{pallet.name}.{name}" for pallet in pallets for name in pallet.constants],
        "items": items,
        "roots": [*calls, *asked, *(kind for kinds in items.values() for kind in kinds)],
        "types": types,
        "names": {one["id"]: codec.type_name_of(one["id"]) for one in types},
    }
    await rpc.close()
    return found


def answer(ask, *asked: object) -> object:
    """What the caller gets, as JSON, however deep it is."""
    from probes import describe

    try:
        return describe(ask(*asked), depth=-1000)
    except Exception as error:
        return {"error": type(error).__name__, "message": str(error)}


def read(side: str, network: str, asked: dict) -> dict:
    sys.path.insert(0, str(ADAPTER))  # for probes.py
    names = load(side)
    with names.Subtensor(network) as client:  # left open, one of bittensor 10 can keep Python from ending
        return read_with(client, names, side, asked)


def read_with(client, names, side: str, asked: dict) -> dict:
    if side == "v11":  # the way the adapter's own queries go
        below = client._chain.open().raw

        def decode(kind: str, data: str) -> object:
            return names._texts(client._chain._ask("decode_scale", kind, data))

    else:
        below = client.substrate
        below.init_runtime()

        def decode(kind: str, data: str) -> object:
            return below.decode_scale(kind, bytes.fromhex(data)).value

    if asked["entries"]:
        type(below).query_map = partialmethod(type(below).query_map, max_results=asked["entries"])
    block, found = asked["block"], {}
    for name in asked["constants"]:
        found[f"constant {name}"] = answer(lambda: client.query_constant(*name.split("."), block))
    for name, (keys, data) in asked["items"].items():
        place = name.split(".")
        if not keys:
            found[name] = answer(lambda: client.query_module(*place, None, block))
            continue
        unused = [decode(kind, one) for kind, one in zip(keys, data)]
        found[name] = {"by an unused key": answer(lambda: client.query_module(*place, unused, block))}
        entries = found[name]["entries"] = answer(lambda: list(client.query_map(*place, None, block)))
        for key, _value in client.query_map(*place, None, block)[:2] if isinstance(entries, list) else ():
            key = [key] if len(keys) == 1 else list(key)
            found[name][f"by the key {key}"] = answer(lambda: client.query_module(*place, key, block))
    for number in asked["blocks"]:
        found[f"block {number}"] = answer(client.get_block_info, number)
    for name, (kind, values) in asked["types"].items():
        found[name] = [answer(decode, kind, one) for one in values]
    return found


# ---- Random values


def compact(number: int) -> bytes:
    """A number the way the chain writes lengths and `Compact` types."""
    for bits, mark in ((6, 0), (14, 1), (30, 2)):
        if number < 1 << bits:
            return (number << 2 | mark).to_bytes(max(1, mark * 2), "little")
    data = number.to_bytes((number.bit_length() + 7) // 8, "little")
    return bytes([len(data) - 4 << 2 | 3]) + data


class Maker:
    """Random values of the chain's types, as the chain would store them."""

    def __init__(self, types: list[dict], seed: int, texts: tuple[str, ...] = TEXTS) -> None:
        self.types = {one["id"]: one["type"]["def"] for one in types}
        self.paths = {one["id"]: "::".join(one["type"].get("path", ())) for one in types}
        self.texts = [text.encode() for text in texts]
        self.random = random.Random(seed)
        self.depths: dict[int, float] = {}

    def about(self, kind: int) -> tuple[str, object]:
        ((name, about),) = self.types[kind].items()
        return name, about

    def choices(self, kind: int) -> list[list[int]]:
        """The types directly inside a value; one list for each variant of an enum."""
        name, about = self.about(kind)
        if name == "variant":
            return [[field["type"] for field in one.get("fields", ())] for one in about.get("variants", ())]
        if name == "composite":
            return [[field["type"] for field in about.get("fields", ())]]
        if name == "tuple":
            return [about]
        return [[about["type"]]] if name in ("array", "sequence", "compact") else [[]]

    def name(self, kind: int) -> str:
        """For a type that the chain gives no name."""
        inner = "" if self.paths[kind] else ", ".join(map(self.name, self.choices(kind)[0]))
        return self.paths[kind] or f"{self.about(kind)[0]} of {inner}"

    def used(self, roots: list[int]) -> list[int]:
        """These types and all types inside them."""
        found, left = set(), list(roots)
        while left:
            kind = left.pop()
            if kind not in found:
                found.add(kind)
                left += [inner for choice in self.choices(kind) for inner in choice]
        return sorted(found)

    def depth(self, kind: int, above: frozenset = frozenset()) -> float:
        """How many types the smallest value has inside each other; infinite if there is no value."""
        if kind in self.depths:
            return self.depths[kind]
        if kind in above:
            return math.inf
        name, about = self.about(kind)
        choices = [[]] if name == "sequence" else self.choices(kind)
        if name == "compact" and self.about(about["type"]) == ("tuple", []):
            choices = []
        inner = above | {kind}
        depth = 1 + min(
            (max((self.depth(one, inner) for one in choice), default=0) for choice in choices),
            default=math.inf,
        )
        if depth < math.inf or not above:
            self.depths[kind] = depth
        return depth

    def number(self, bits: int) -> int:
        some = (0, 1, 2 ** (bits - 1), 2**bits - 1)
        return self.random.choice((*some, *(self.random.getrandbits(size) for size in (bits, bits // 2))))

    def bits(self, kind: int) -> int:
        name, about = self.about(kind)
        while name != "primitive":  # a type that wraps a number
            name, about = self.about(self.choices(kind)[0][0])
        return int(about[1:])

    def is_byte(self, kind: int) -> bool:
        return self.about(kind) == ("primitive", "u8")

    def make(self, kind: int, room: int = 5) -> bytes:
        name, about = self.about(kind)
        if name == "primitive":
            if about == "bool":
                return self.random.choice((b"\0", b"\1"))
            if about == "str":
                data = self.random.choice(self.texts)
                return compact(len(data)) + data
            return self.number(int(about[1:])).to_bytes(int(about[1:]) // 8, "little")
        if name == "compact":
            return compact(self.number(self.bits(about["type"])))
        if name == "array" and self.is_byte(about["type"]):  # keys, hashes and signatures
            return self.random.randbytes(about["len"])
        if name == "sequence" and self.is_byte(about["type"]):
            some = self.random.randbytes(self.random.randrange(9))
            data = self.random.choice((some, self.random.choice(self.texts)))
            return compact(len(data)) + data
        if name == "sequence":
            count = self.random.randrange(4) if room > 0 and self.depth(about["type"]) < math.inf else 0
            return compact(count) + self.join([about["type"]] * count, room)
        if name == "array":
            return self.join([about["type"]] * about["len"], room)
        if name != "variant":
            return self.join(self.choices(kind)[0], room)
        depths = [max((self.depth(one) for one in choice), default=0) for choice in self.choices(kind)]
        most = max(room, min(depths))
        one = self.random.choice([one for one, depth in zip(about["variants"], depths) if depth <= most])
        head = bytes([one["index"]])
        if re.fullmatch(r"Raw[1-9]\d*", one["name"]) and self.random.random() < 0.5:  # a commitment
            size = int(one["name"][3:])
            return head + ((self.random.choice(self.texts) or b"-") * size)[:size]
        return head + self.join([field["type"] for field in one.get("fields", ())], room)

    def join(self, kinds: list[int], room: int) -> bytes:
        return b"".join(self.make(kind, room - 1) for kind in kinds)


# ---- Both together


def failures(answers: object) -> Iterator[dict]:
    """The errors among the answers."""
    if isinstance(answers, dict):
        if answers.keys() == {"error", "message"}:
            yield answers
        answers = list(answers.values())
    if isinstance(answers, list):
        for one in answers:
            yield from failures(one)


def judge(name: str, one: object, two: object) -> tuple[str, str]:
    """Every question here has an answer, so an error is never the right one, not even on both sides."""
    sys.path.insert(0, str(ROOT))
    from auditor.migrate import prove

    failed, kinds = list(failures([one, two])), [{e["error"] for e in failures(side)} for side in (one, two)]
    if any(map(prove.is_gone, failed)):
        return LOST, "the node no longer has that block"
    if any(map(prove.is_lost, failed)):
        return LOST, "the connection failed"
    if name in KNOWN_ITEMS and not kinds[0]:
        parts = [part for part in one if one[part] != two.get(part)]
        if all(part.startswith("by ") and two.get(part, {}).get("error") == "ValueError" for part in parts):
            return KNOWN, KNOWN_ITEMS[name]
    if failed:
        return (LOST if kinds[0] == kinds[1] else DIFFERENT), "; ".join(
            sorted({f"{e['error']}: {e['message'][:100]}" for e in failed})
        )
    if one == two:
        return SAME, ""
    block = prove.KNOWN_DIFFERENCES["get_block_info"]
    if name.startswith("type "):  # one with calls inside it
        known = all(place.endswith("['call_hash']") for place, _, _ in prove.differences(one, two))
    else:
        known = name.startswith("block ") and block.covers(one, two)
    return (KNOWN, block.why) if known else (DIFFERENT, "")


def questions(chain: dict, entries: int | None, seed: int = SEED) -> tuple[dict, dict[str, str]]:
    """What both sides are asked, and the group that each question belongs to."""

    def number(kind: str) -> int:
        return int(kind.rpartition(":")[2])

    maker = Maker(chain["types"], seed)
    unused = Maker(chain["types"], seed, texts=("some key",))  # both SDKs take a key like "0x41" for hex
    items = {
        name: (keys, [unused.make(number(kind)).hex() for kind in keys])
        for name, (*keys, _value) in chain["items"].items()
    }
    types = {
        f"type {kind}: {chain['names'][str(kind)] or maker.name(kind)}": (
            f"scale_info::{kind}",
            [maker.make(kind).hex() for _ in range(VALUES)],
        )
        for kind in maker.used([number(kind) for kind in chain["roots"]])
        if maker.depth(kind) < math.inf
    }
    asked = {name: chain[name] for name in ("block", "blocks", "constants")}
    asked |= {"entries": entries, "items": items, "types": types}
    groups = {
        **dict.fromkeys((f"constant {name}" for name in chain["constants"]), "every constant"),
        **dict.fromkeys(items, "every storage item"),
        **dict.fromkeys((f"block {number}" for number in chain["blocks"]), "whole blocks"),
        **dict.fromkeys(types, f"every type, {VALUES} random values each"),
    }
    return asked, groups


def run(pythons: dict[str, str], network: str, entries: int | None = None) -> list[Row]:
    script = Path(__file__).resolve()
    chain = Child(pythons["v11"], script, "list", network).result(120)
    asked, groups = questions(chain, entries)
    with tempfile.TemporaryDirectory(prefix="slra-raw-") as folder:
        file = Path(folder) / "questions.json"
        file.write_text(json.dumps(asked), encoding="utf-8")
        children = {side: Child(pythons[side], script, "read", side, network, file) for side in SIDES}
        answers = {side: child.result(900) for side, child in children.items()}
    rows = []
    for name, group in groups.items():
        one, two = answers["v10"][name], answers["v11"][name]
        status, why = judge(name, one, two)
        keep = (None, None) if status == SAME else (one, two)
        rows.append(Row("raw", group, name, status, *keep, why))
    return rows


def main() -> int:
    if sys.argv[1:2] == ["list"]:
        import asyncio

        give(asyncio.run(chain_has(sys.argv[2])))
        return 0
    if sys.argv[1:2] == ["read"]:
        give(read(*sys.argv[2:4], json.loads(Path(sys.argv[4]).read_text(encoding="utf-8"))))
        return 0
    parser = arguments(__doc__, wallets=False, network=True)
    parser.add_argument("--entries", type=int, help="read only so many entries of each map (default: all)")
    args = parser.parse_args()
    return finish(run(interpreters(args), args.network, args.entries), args.out)


if __name__ == "__main__":
    raise SystemExit(main())
