"""Does the tool read a subnet's rules rightly? Asked again of the node, for every subnet.

    python3 tools/check_rules.py [--names] [REPORT.json]

`rules` reads each setting from where the chain stores it, and takes the chain's own default where nothing is stored. A
node can be asked for its own list of most of them, which its own program puts together. Here the two are compared on
every subnet. When an update of the chain changes a default, a place or a shape, this check fails.

Of the others a wrong name would show nothing but the default, for ever. So all of them are looked up in the catalogue that
the chain itself carries: is there such an item, is its key made in the same way, and what does the chain take where
nothing is stored?

It reads the main network, about ten seconds, and needs no key and no bittensor. Exit 1: on some subnet the two differ, or
there was nothing to compare.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor.accounts import u16  # noqa: E402
from auditor.chain import AT_ONCE, ChainError, node  # noqa: E402
from auditor.rulebook import RULES, Rule, book, read  # noqa: E402
from auditor.scores import numbers  # noqa: E402

API = "SubnetInfoRuntimeApi_get_subnet_hyperparams_v3"
THEIRS = {  # item of the chain -> its name, or names, in the node's list
    "NetworkRegistrationAllowed": "registration_allowed",
    "MinBurn": "min_burn",
    "MaxBurn": "max_burn",
    "BurnHalfLife": "burn_half_life",
    "BurnIncreaseMult": "burn_increase_mult",
    "CollateralLockShare": "collateral_lock_share",
    "CollateralDrainRatio": "collateral_drain_ratio",
    "MaxRegistrationsPerBlock": "max_regs_per_block",
    "ImmunityPeriod": "immunity_period",
    "SubnetEmissionWeights": ("owner_emission", "validator_emission", "miner_emission"),
    "SubnetEpochConsensus": "epoch_consensus",
    "Tempo": "tempo",
    "CommitRevealWeightsEnabled": "commit_reveal_weights_enabled",
    "RevealPeriodEpochs": "commit_reveal_period",
    "WeightsVersionKey": "weights_version",
    "WeightsSetRateLimit": "weights_rate_limit",
    "MinAllowedWeights": "min_allowed_weights",
    "MaxAllowedValidators": "max_validators",
    "ActivityCutoffFactorMilli": "activity_cutoff_factor",
    "MinChildkeyTakePerSubnet": "min_childkey_take",
    "Kappa": "kappa",
    "Yuma3On": "yuma_version",
    "BondsMovingAverage": "bonds_moving_avg",
    "BondsResetOn": "bonds_reset_enabled",
    "LiquidAlphaOn": "liquid_alpha_enabled",
    "AlphaValues": ("alpha_low", "alpha_high"),
    "ServingRateLimit": "serving_rate_limit",
    "SubtokenEnabled": "subnet_is_active",
    "TransferToggle": "transfers_enabled",
    "OwnerCutAutoLockEnabled": "owner_cut_auto_lock_enabled",
    "SubnetGammaEnabled": "gamma_enabled",
}


def _compact(data: bytes, at: int) -> tuple[int, int]:
    mode = data[at] & 3
    if mode == 3:
        end = at + 5 + (data[at] >> 2)
        return int.from_bytes(data[at + 1 : end], "little"), end
    end = at + (1 << mode)
    return int.from_bytes(data[at:end], "little") >> 2, end


def their_list(data: bytes) -> dict[str, int]:
    """Name -> value, as the node puts them together: a tag tells how each value is written."""
    if data[0] != 1:
        raise ChainError("the node has no list for a subnet that is there")
    count, at = _compact(data, 1)
    found = {}
    for _ in range(count):
        size, at = _compact(data, at)
        name, at = data[at : at + size].decode(), at + size
        tag, at = data[at], at + 1
        if 1 <= tag <= 5:
            found[name], at = _compact(data, at)
        elif tag in (0, 6, 7):
            end = at + {0: 1, 6: 8, 7: 16}[tag]
            found[name], at = int.from_bytes(data[at:end], "little"), end
        else:
            raise ChainError(f"the node writes {name} in a way that this check does not know")
    return found


HASHERS = {2: "blake2", 5: "twox64", 6: "identity"}  # as numbered in the catalogue -> as the tool names them


def catalogue(data: bytes, item: str) -> list[tuple[str, bytes | None]]:
    """How the chain's own catalogue describes an item with one key: the hasher of the key, and the default."""
    raw, found, at = _short(item), [], -1
    while (at := data.find(raw, at + 1)) >= 0:
        here = at + len(raw)
        try:
            always, single, hashers, hasher = data[here], data[here + 1], data[here + 2], data[here + 3]
            if always > 1 or single != 1 or hashers != 1 << 2 or hasher not in HASHERS:
                continue  # the same word as the name of something else
            _, here = _compact(data, here + 4)  # what the key is
            _, here = _compact(data, here)  # what the value is
            size, here = _compact(data, here)
            found.append((HASHERS[hasher], data[here : here + size] if always else None))
        except IndexError:
            continue
    return found


def _short(name: str) -> bytes:
    return bytes([len(name) << 2]) + name.encode()


def as_described(rule: Rule, described: list[tuple[str, bytes | None]]) -> bool:
    """Is there one such item, with the key and the default that the tool takes?"""
    if len(described) != 1 or described[0][0] != rule.hasher:
        return False
    default = described[0][1]
    return read(rule, default) == read(rule, None)


def ours(item: str, value: object) -> tuple[int, ...]:
    if item == "SubnetEmissionWeights":
        return tuple(value[2:])
    if item == "Yuma3On":
        return (3 if value else 2,)
    return value if isinstance(value, tuple) else (value,)


def main(arguments: list[str]) -> int:
    ask = node("finney")
    at = str(ask("chain_getFinalizedHead", []))
    block = int(ask("chain_getHeader", [at])["number"], 16)
    books = book(ask, numbers(ask, at), at)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        told = pool.map(lambda one: str(ask("state_call", [API, "0x" + u16(one).hex(), at])), books)
        lists = {netuid: their_list(bytes.fromhex(one[2:])) for netuid, one in zip(books, told)}
    chain = bytes.fromhex(str(ask("state_getMetadata", [at]))[2:])
    wrong = [rule.item for rule in RULES if not as_described(rule, catalogue(chain, rule.item))]
    same, differ = 0, []
    for rule in RULES:
        if rule.item not in THEIRS:
            continue
        names = THEIRS[rule.item]
        for netuid, some in books.items():
            here = ours(rule.item, read(rule, some[rule.item]))
            there = tuple(
                lists[netuid].get(name) for name in (names if isinstance(names, tuple) else (names,))
            )
            if here == there:
                same += 1
            else:
                differ.append((netuid, rule.item, here, there))
    report = {
        "schema": "slra-rule-check/1",
        "network": "finney",
        "block": block,
        "subnets": len(books),
        "rules": len(THEIRS),
        "values": same + len(differ),
        "same": same,
        "not_compared": sorted({rule.item for rule in RULES} - set(THEIRS)),
        "as_in_the_catalogue": len(RULES) - len(wrong),
    }
    for name in arguments:
        if name != "--names":
            Path(name).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if "--names" in arguments:
        for netuid, item, here, there in differ:
            print(
                f"subnet {netuid}, {item}: {', '.join(map(str, here))} here, {', '.join(map(str, there))} from the node"
            )
    print(
        f"Block {block:,}: {same:,} of {same + len(differ):,} values are what the node itself answers: "
        f"{len(THEIRS)} rules on each of {len(books)} subnets."
    )
    if differ:
        print("Of these rules: " + ", ".join(sorted({item for _, item, _, _ in differ})))
    print(
        f"{len(RULES) - len(wrong)} of {len(RULES)} rules have the name, the key and the default that the chain's own catalogue gives."
    )
    if wrong:
        print("Not so: " + ", ".join(wrong))
    return 0 if same and not differ and not wrong else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ChainError as error:
        print(f"Not checked to the end: {error}", file=sys.stderr)
        raise SystemExit(3) from None
