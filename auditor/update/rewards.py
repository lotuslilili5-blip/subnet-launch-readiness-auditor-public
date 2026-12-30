"""Who gets a subnet's rewards, and which part of them no miner gets.

Two things on the chain decide that. The owner divides all that the subnet pays (SubnetEmissionWeights): a part can be
burned or recycled at once, and the rest goes to miners, validators, the owner and, as credits for services of
other subnets, to the owner again. Then the miners' part
can go to neurons of the owner; the chain burns or recycles that too, and notes which part of the miners' part it was
(MinerBurned). Only both together say what no miner gets.
"""

from __future__ import annotations

from dataclasses import astuple, dataclass, fields

from auditor.chain import Split


@dataclass(frozen=True)
class Shares:
    """What becomes of all that a subnet pays, in parts of one."""

    miners: float
    validators: float
    owner: float
    burned: float
    recycled: float
    others: float


def held_back(noted: float | None, divided: Split | None) -> float | None:
    """Of the rewards that neither the validators nor the owner get, the part that is burned or recycled instead of paid
    to miners. ``noted``: what the chain notes of the miners' part. None: the chain has no note of it."""
    if divided is None or not divided.burned + divided.recycled:
        return noted
    gone = divided.burned + divided.recycled
    return min(1.0, round((gone + divided.miners * (noted or 0.0)) / (gone + divided.miners), 4))


def left(held: float, divided: Split | Shares) -> float:
    """What the miners get of all, from what is held back of that which neither the validators nor the owner get."""
    return round((divided.burned + divided.recycled + divided.miners) * (1 - held), 4)


def shared(divided: Split, noted: float = 0.0, recycles: bool = False, earning: float = 1.0) -> Shares:
    """``recycles``: what goes to neurons of the owner is recycled and not burned. ``earning``: of the miners' part, that of
    the mechanisms where some neuron earns; where none does, the validators get it. The chain's note is of the others.
    """
    paid = divided.miners * earning
    gone = paid * noted
    parts = {
        "miners": paid - gone,
        "validators": divided.validators + divided.miners - paid,
        "owner": divided.owner,
        "burned": divided.burned + (0.0 if recycles else gone),
        "recycled": divided.recycled + (gone if recycles else 0.0),
        "others": divided.others,
    }
    return Shares(**{name: round(value, 4) for name, value in parts.items()})


# ---- In words

NAMES = {"others": "credits with other subnets"}
CALL = "That is a call on the chain, and not a change of the code."


def part(share: float) -> str:
    """Keep small recorded shares distinct from zero, and near-total shares from 100%."""
    if 0 < share < 0.0001:
        return "under 0.01 %"
    if 0.9999 < share < 1:
        return "over 99.99 %"
    if 0 < share < 0.01 or 0.99 < share < 1:
        return f"{share * 100:.2f}".rstrip("0").rstrip(".") + " %"
    return f"{share * 100:.0f} %"


def whose(divided: Split | Shares) -> str:
    """Of which rewards a part is held back. Where the split itself burns some, that was not all the miners' before."""
    if divided.burned + divided.recycled:
        return "of the rewards that neither validators nor owner get"
    return "of the miners' rewards"


def words(some: Shares | None) -> str:
    """All that are not zero, and the miners always."""
    if some is None:
        return "none are paid now"
    named = zip((NAMES.get(one.name, one.name) for one in fields(some)), astuple(some))
    return ", ".join(f"{name} {part(value)}" for name, value in named if value > 0 or name == "miners")


def alike(old: Shares, new: Shares) -> bool:
    """Keep the existing whole-percent alert threshold independent of display precision."""
    return all(round(a * 100) == round(b * 100) for a, b in zip(astuple(old), astuple(new)))


def difference(old: Shares, new: Shares) -> str:
    named = zip((NAMES.get(one.name, one.name) for one in fields(old)), astuple(old), astuple(new))
    said = [f"{name} from {part(a)} to {part(b)}" for name, a, b in named if part(a) != part(b)]
    return ", ".join(said) or "by less than one percent"
