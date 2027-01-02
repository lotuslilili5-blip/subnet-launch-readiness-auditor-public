"""Compare sampled and per-block costs and miner pay. Read-only, using the public archive.

python3 tools/recheck_join.py --last 9849600 --out demo-reports/join-recheck.json

To add the product comparisons offline, use --offline-product --out on a complete report.

The first write fixes every position before fetching fees or payout events. The first
five (ten for 67 and 105) get the full event check for their first three days. Both
methods stop at the same horizon. Amounts are in rao until the report is written.
"""

import argparse
import json
import math
import random
import sys
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auditor.accounts import hashed, key_of, list_in, number_in, u16
from auditor.chain import RAO, ChainError, _several, node, storage_key
from auditor.scores import HISTORY, _APART, _until
from auditor.why import EVENTS, booked

NETS = (3, 12, 67, 105, 1)
SEED = 20270101
STEP = 3600
DAY = 7200
SPAN = 3 * DAY
VERSION = 2
EXTRA_INTERVALS = (9_698_400, 9_730_800)


def income_count(net):
    return 10 if net in (67, 105) else 5


def targeted(history):
    """All positions observed to have entered during the two nominated intervals."""
    return [
        [uid, e]
        for b in EXTRA_INTERVALS
        for uid, e in enumerate(history.get(b + STEP, []))
        if b < e <= b + STEP
    ]


COUNTER = "RAORecycledForRegistration"
LAST = "LastMechansimStepBlock"  # spelling used by the runtime


def charge(before, after, count, locked, *, confirmed_free=False):
    if before is None or after is None or after < before or count <= 0 or locked >= 65535:
        return None
    if after == before and not confirmed_free:
        return None
    return (after - before) * 65535 / (count * (65535 - locked))


def trajectory(start, sales, burn, rule, *, stop=None, change=None, new=None):
    """Walk price changes between registration blocks, including one possible rule switch."""

    def fall(blocks):
        minimum, maximum = rule["MinBurn"], rule["MaxBurn"]
        return min(maximum, max(minimum, burn * 2 ** (-blocks / rule["BurnHalfLife"])))

    amounts, recycled = {}, 0
    for block, count in sales:
        if change is not None and block >= change:
            burn = fall(change - 1 - start)
            start, rule, change = change - 1, new, None
        burn = fall(block - start)
        subtotal = 0
        for _ in range(count):
            subtotal += burn
            burn = min(rule["MaxBurn"], max(rule["MinBurn"], burn * (rule["BurnIncreaseMult"] / 2**64)))
        amounts[block] = subtotal / count
        recycled += subtotal * (65535 - rule["CollateralLockShare"]) / 65535
        start = block
    if change is not None:
        burn = fall(change - 1 - start)
        start, rule = change - 1, new
    return amounts, recycled, fall(stop - start) if stop is not None else burn


def prices(start, registrations, burn, half, multiplier, floor, ceiling, total):
    sales = sorted(Counter(registrations).items())
    if total is None or not half:
        return dict.fromkeys(registrations)
    rule = dict(
        MinBurn=floor,
        MaxBurn=ceiling,
        BurnHalfLife=half,
        BurnIncreaseMult=multiplier * 2**64,
        CollateralLockShare=0,
    )
    values, scale, _ = trajectory(start, sales, burn, rule)
    if scale == 0:
        return dict.fromkeys(registrations, 0 if total == 0 else None)
    return {b: value * total / scale for b, value in values.items()}


def fit_error(recycled, observed, last, closing):
    return abs(recycled - observed) / max(1000, observed) + abs(last - closing) / max(1000, closing)


def fit_change(start, stop, registrations, burn, final, delta, old, new):
    """Choose only from endpoint evidence. Never fit to the sampled entry costs."""
    sales = sorted(Counter(registrations).items())
    fit = {"candidates": 0}
    if delta is None or delta < 0 or not old["BurnHalfLife"] or not new["BurnHalfLife"]:
        return None, fit
    best = None
    for block in range(start + 1, stop + 1):
        values, recycled, last = trajectory(start, sales, burn, old, stop=stop, change=block, new=new)
        error = fit_error(recycled, delta, last, final)
        if error <= 0.01:
            fit["candidates"] += 1
        if best is None or error < fit["error"]:
            best = values, recycled
            fit.update(
                first_new_block=block,
                error=error,
                counter_residual_rao=recycled - delta,
                closing_residual_rao=last - final,
            )
    if not fit["candidates"] or best is None:
        return None, fit
    values, recycled = best
    if recycled == 0:
        return (values if delta == 0 else None), fit
    return {e: charge * delta / recycled for e, charge in values.items()}, fit


def price(tao, alpha):
    return tao / alpha if alpha and tao is not None else None


def actual(payouts, entered, end):
    total = 0
    for block, (amount, rate) in payouts.items():
        if entered < block <= end:
            if amount is None or rate is None:
                return None
            total += amount * rate
    return total


def interval(left, right, count, rate, lost):
    if not count:
        return 0
    if rate is None or left is None or (not lost and right is None):
        return None
    return (left if lost else (left + right) / 2) * count * rate


def paid(cost, income):
    return None if cost is None or income is None else income >= cost


def draw(net, positions):
    population = sorted(positions)
    return random.Random(SEED + net).sample(population, min(40, len(population)))


class Archive:
    def __init__(self, ask):
        self.ask = ask
        self.hashes = {}

    def read(self, queries):
        """Batch block hashes and then storage, keeping missing entries explicit."""
        missing = sorted(set(queries) - self.hashes.keys())
        for i in range(0, len(missing), 200):
            batch = missing[i : i + 200]
            hashes = self.ask("chain_getBlockHash", [batch])
            if not all(hashes):
                raise ChainError("missing historical block hash")
            self.hashes.update(zip(batch, hashes, strict=True))
        found = _several(self.ask, [(keys, self.hashes[b]) for b, keys in queries.items()])
        return dict(zip(queries, found, strict=True))


@cache
def slot(net, uid):
    return key_of("BlockAtRegistration", u16(net), u16(uid))


def cohort(chain, net, points):
    """Use (UID, registration block) as the identity, even if one key registers twice."""
    n, owner, hot, permit = [
        storage_key(k, net) for k in ("SubnetworkN", "SubnetOwner", "SubnetOwnerHotkey", "ValidatorPermit")
    ]
    mech = storage_key("MechanismCountCurrent", net, "twox64")
    meta = chain.read({b: [n, owner, hot, permit, mech] for b in points})
    slots = chain.read(
        {b: [slot(net, uid) for uid in range(number_in(row[n], 2))] for b, row in meta.items()}
    )
    history = {b: [number_in(data, 8) for data in row.values()] for b, row in slots.items()}
    seen, validators, earning, excluded = set(), set(), set(), set()
    first = defaultdict(list)
    for b, entries in history.items():
        if b == points[0]:
            continue
        rights = list_in(meta[b][permit], "?")
        for uid, e in enumerate(entries):
            if points[0] < e <= points[-1] - 10 * DAY:
                if (uid, e) not in seen:
                    first[b].append((uid, e))
                    seen.add((uid, e))
                if uid < len(rights) and rights[uid][0]:
                    validators.add((uid, e))

    keys = {b: [key_of("Keys", u16(net), u16(uid)) for uid, _ in items] for b, items in first.items()}
    hotkeys = chain.read(keys)
    owners = chain.read(
        {b: [key_of("Owner", hashed(h)) for h in row.values() if h] for b, row in hotkeys.items()}
    )
    for b, row in hotkeys.items():
        for position, h in zip(first[b], row.values(), strict=True):
            if not h or h == meta[b][hot] or owners[b][key_of("Owner", hashed(h))] == meta[b][owner]:
                excluded.add(position)

    if validators:
        scores = chain.read(
            {
                b: [
                    key_of("Incentive", u16(net + i * _APART))
                    for i in range(max(1, number_in(row[mech], 1, 1)))
                ]
                for b, row in meta.items()
            }
        )
        for b, row in scores.items():
            for data in row.values():
                for uid, (amount,) in enumerate(list_in(data, "H")):
                    if amount and uid < len(history[b]):
                        earning.add((uid, history[b][uid]))
    eligible = seen - excluded - (validators - earning)
    return history, {"eligible": len(eligible), "sample": draw(net, eligible)}


def select(chain, last, out):
    points = list(range(last - 30 * DAY, last + 1, STEP))
    report = {
        "archive": HISTORY,
        "first": points[0],
        "last": last,
        "step": STEP,
        "points": len(points),
        "seed_plus_netuid": SEED,
        "blocks_after_entry": SPAN,
        "subnets": {},
    }
    histories = {}
    for net in NETS:
        history, group = cohort(chain, net, points)
        histories[net] = history
        report["subnets"][str(net)] = group
        print(net, group["eligible"], "eligible;", len(group["sample"]), "selected", flush=True)
    report["last_hash"] = chain.hashes[last]
    report["sample_fields"] = ["uid", "registered"]
    prepare(report, histories, out)
    return report, histories


def same_plan(current, saved):
    for key in (
        "version",
        "archive",
        "first",
        "last",
        "last_hash",
        "step",
        "blocks_after_entry",
        "seed_plus_netuid",
    ):
        if current.get(key) != saved.get(key):
            return False
    if current["subnets"].keys() != saved.get("subnets", {}).keys():
        return False
    for net, group in current["subnets"].items():
        previous_group = saved["subnets"][net]
        if any(group.get(key) != previous_group.get(key) for key in ("sample", "eligible", "income_first_n")):
            return False
    return current.get("targeted", {}).get("sample") == saved.get("targeted", {}).get("sample")


def prepare(report, histories, out):
    """Persist the selection first. Only reuse measurements for the identical plan."""
    report["version"] = VERSION
    report.pop("income_first_n", None)
    for net, group in report["subnets"].items():
        group["sample"] = [list(pair) for pair in group["sample"]]
        group["income_first_n"] = income_count(int(net))
    report["targeted"] = {
        "subnet": 3,
        "interval_starts": list(EXTRA_INTERVALS),
        "sample": targeted(histories[3]),
    }
    if out.exists():
        saved = json.loads(out.read_text(encoding="utf-8"))
        if same_plan(report, saved):
            report.update(saved)
            return
    report["stage"] = "selected"
    save(out, report)


def save(out, report):
    temp = out.with_suffix(".tmp")
    temp.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(out)


def previous(block):
    return (block - 1) // STEP * STEP


# Burn itself moves on sales and with time. Only changes to the parameters
# below are evidence of a changed pricing rule. Keep the raw fixed-point unit.
RULES = {
    "MinBurn": (8, 500_000),
    "MaxBurn": (8, 100 * RAO),
    "BurnHalfLife": (2, 360),
    "BurnIncreaseMult": (16, round(1.26 * 2**64)),
    "CollateralLockShare": (2, 0),
}


def rule_changes(states, sample):
    """Report bounds, not an inferred change block or who caused the change."""
    intervals = defaultdict(list)
    ordered = sorted(states)
    for a, b in zip(ordered, ordered[1:]):
        for name, old in states[a].items():
            new = states[b][name]
            if new != old:
                intervals[previous(b)].append(
                    {
                        "after_block": a,
                        "by_block": b,
                        "field": name,
                        "before": old,
                        "after": new,
                    }
                )
    return [
        {
            "start": b,
            "end": b + STEP,
            "changes": changes,
            "positions": [[uid, e] for uid, e in sample if previous(e) == b],
        }
        for b, changes in intervals.items()
    ]


FEE_FIELDS = ("Burn", *RULES, COUNTER, "RegistrationsThisBlock", "SubnetworkN")
PAY_FIELDS = (LAST, "Tempo", "SubnetTAO", "SubnetAlphaIn")


def checkpoints(chain, points):
    """The same historical state serves all five subnets at a checkpoint."""
    keys = [storage_key(k, net) for net in NETS for k in FEE_FIELDS + PAY_FIELDS]
    return chain.read({b: keys for b in points})


def fees(chain, net, sample, history, snapshots):
    """Include all observed registrations in the scale, even non-miners and non-sampled positions."""
    fields = {name: storage_key(name, net) for name in FEE_FIELDS}
    entries = {e for _, e in sample}
    starts = {previous(e) for e in entries}
    # Include adjacent checkpoints across the eligible window even if the
    # random draw contains no registration in one of the changed intervals.
    blocks = {b for b in history if b <= max(history) - 10 * DAY} | entries | {b - 1 for b in entries}
    raw = {b: snapshots[b] for b in blocks if b in snapshots}
    raw.update(chain.read({b: list(fields.values()) for b in sorted(blocks - raw.keys())}))

    def get(b, name, length=8, default=None):
        data = raw[b][fields[name]]
        return number_in(data, length) if data is not None else default

    rules = {b: {k: get(b, k, *definition) for k, definition in RULES.items()} for b in raw}
    changes = rule_changes(rules, sample)
    windows = {item["start"]: item for item in changes}
    estimated, direct, reasons = {}, {}, {}
    for start in sorted(starts | windows.keys()):
        end = start + STEP
        sales = [e for e in history[end] if start < e <= end]
        rule = rules[start]
        burn = get(start, "Burn", 8, 100_000_000)
        final = get(end, "Burn", 8, 100_000_000)
        if start in windows:
            window = windows[start]
            window["observed_registrations"] = len(sales)
            window["method"] = "old rule and interval scaling"
            if rules[end] != rule:
                first, last = get(start, COUNTER), get(end, COUNTER)
                delta = last - first if None not in (first, last) else None
                values, fit = fit_change(start, end, sales, burn, final, delta, rule, rules[end])
                window["fit"] = fit
                if values is not None:
                    window["method"] = "minimum endpoint error, rescaled"
                    estimated.update(values)
                    continue
        free = not burn and not rule["MinBurn"] and not final
        gross = charge(
            get(start, COUNTER), get(end, COUNTER), 1, rule["CollateralLockShare"], confirmed_free=free
        )
        estimated.update(
            prices(
                start,
                sales,
                burn,
                rule["BurnHalfLife"],
                rule["BurnIncreaseMult"] / 2**64,
                rule["MinBurn"],
                rule["MaxBurn"],
                gross,
            )
        )
    # A runtime can clear the per-block registration count. Count the
    # registrations in the state of e itself, never in a later sample.
    fallback = chain.read(
        {
            e: [slot(net, uid) for uid in range(get(e, "SubnetworkN", 2, 0))]
            for e in sorted(entries)
            if not get(e, "RegistrationsThisBlock", 2)
        }
    )
    evidence = {}
    for e in entries:
        source = "RegistrationsThisBlock"
        count = get(e, source, 2, 0)
        if e in fallback:
            source = "BlockAtRegistration"
            count = sum(number_in(v, 8) == e for v in fallback[e].values())
        evidence[e] = {
            "registrations": count,
            "count_source": source,
            "lock_share": rules[e]["CollateralLockShare"],
        }
        a, b = get(e - 1, COUNTER), get(e, COUNTER)
        evidence[e]["counter_delta_rao"] = None if a is None or b is None else b - a
        free = all(get(p, "Burn") == 0 and rules[p]["MinBurn"] == 0 for p in (e - 1, e))
        direct[e] = charge(a, b, count, rules[e]["CollateralLockShare"], confirmed_free=free)
        if direct[e] is None:
            if a is None or b is None:
                reasons[e] = "missing fee counter"
            elif a == b:
                reasons[e] = "unchanged fee counter"
            elif b < a:
                reasons[e] = "decreased fee counter"
            elif not count:
                reasons[e] = "no registration count"
            else:
                reasons[e] = "entire fee locked"
    return estimated, direct, reasons, changes, evidence


def points_for(e):
    return range(previous(e), previous(e + SPAN) + 2 * STEP, STEP)


def balance(row, net):
    return price(
        *(
            number_in(row[storage_key(k, net)], 8) if row[storage_key(k, net)] else None
            for k in ("SubnetTAO", "SubnetAlphaIn")
        )
    )


def steps(chain, net, selected, snapshots=None):
    """Walk the previous-payout pointers. Tempo only predicts which blocks to ask together."""
    last, tempo = storage_key(LAST, net), storage_key("Tempo", net)
    heads = sorted({b for _, e in selected for b in points_for(e)})
    keys = [last, tempo, storage_key("SubnetTAO", net), storage_key("SubnetAlphaIn", net)]
    ends = snapshots if snapshots is not None else chain.read({b: keys for b in heads})
    recent = {b: number_in(row[last], 8) for b, row in ends.items()}
    windows = [(e, recent[points_for(e)[-1]]) for _, e in selected]
    if any(end <= e for e, end in windows):
        raise ChainError("missing final payout pointer")
    guesses = {
        p
        for start, end in windows
        for p in range(end, start, -number_in(ends[points_for(start)[-1]][tempo], 2, 360))
    }
    slots = [slot(net, uid) for uid in sorted({uid for uid, _ in selected})]
    before = {}
    while guesses:
        rows = chain.read({p - 1: [last, *slots] for p in sorted(guesses)})
        before.update({b + 1: row for b, row in rows.items()})
        guesses = set()
        events = set()
        for start, p in windows:
            while p > start:
                if p not in before:
                    guesses.add(p)
                    break
                events.add(p)
                earlier = number_in(before[p][last], 8)
                if not 0 < earlier < p:
                    raise ChainError(f"broken payout pointer before {p}")
                p = earlier
    return recent, {b: balance(row, net) for b, row in ends.items()}, {p: before[p] for p in sorted(events)}


def records(chain, net, blocks):
    """Read events and valuation at each payout together. Use the existing event decoder."""
    mech = storage_key("MechanismCountCurrent", net, "twox64")
    sold = storage_key("RegistrationsThisBlock", net)
    keys = [
        EVENTS,
        sold,
        mech,
        storage_key("SubnetTAO", net),
        storage_key("SubnetAlphaIn", net),
        key_of("Incentive", u16(net)),
    ]
    result = {}
    for i in range(0, len(blocks), 96):
        rows = chain.read({p: keys for p in blocks[i : i + 96]})
        more = {
            p: [key_of("Incentive", u16(net + k * _APART)) for k in range(1, number_in(row[mech], 1, 1))]
            for p, row in rows.items()
        }
        extra = chain.read({p: other for p, other in more.items() if other})
        for p, row in rows.items():
            row.update(extra.get(p, {}))
            try:
                amounts = booked(Stored(row), net, p, chain.hashes[p])
            except ChainError:
                amounts = None
            result[p] = (amounts, balance(row, net))
    return result


class Stored:
    """Supply booked() with the block's prefetched state_queryStorageAt response."""

    def __init__(self, row):
        self.row = row

    def many(self, queries):
        def answer(method, params):
            if method != "state_queryStorageAt":
                raise ValueError(method)
            return [
                {
                    "changes": [
                        [key, None if self.row[key] is None else "0x" + self.row[key].hex()]
                        for key in params[0]
                    ]
                }
            ]

        return [answer(*query) for query in queries]


def earnings(position, history, last, rates, before, records_by_block, net):
    uid, e = position
    end = e + SPAN
    sampled = 0
    series = {}
    problems = {}
    positives = 0
    sampled_positive = 0
    for p, row in before.items():
        if not e < p <= end:
            continue
        registered = number_in(row[slot(net, uid)], 8)
        if registered != e:
            if registered < e:
                problems["event_income"] = "registration missing before payout"
            continue
        amounts, rate = records_by_block[p]
        amount = amounts[uid] if amounts is not None and uid < len(amounts) else None
        series[p] = amount, rate
        if amount is None:
            problems["event_income"] = "missing or ambiguous payout event"
        elif rate is None:
            problems["event_income"] = "missing or empty pool at payout"
        elif amount:
            positives += 1

    def at(b):
        if b <= e or last[b] <= e:
            return 0
        amounts, _ = records_by_block[last[b]]
        return amounts[uid] if amounts is not None and uid < len(amounts) else None

    for b in points_for(e)[1:]:
        start = b - STEP
        registration = history[b][uid] if uid < len(history[b]) else None
        if not registration or registration < e:
            problems["sample_income"] = "registration missing at sample"
            break
        lost = registration != e
        stop = min(end, registration if lost else b)
        count = sum(max(start, e) < p <= stop for p in before)
        right = None if lost else at(b)
        if right:
            sampled_positive += 1
        part = interval(at(start), right, count, rates[b], lost)
        if part is None:
            problems["sample_income"] = (
                "missing or empty pool at sample" if rates[b] is None else "missing payout at sample"
            )
            break
        sampled += part
        if lost:
            break
    return {
        "sample_income": None if "sample_income" in problems else sampled,
        "event_income": None if "event_income" in problems else actual(series, e, end),
        "end": end,
        "payouts_in_window": sum(e < p <= end for p in before),
        "payouts_while_held": len(series),
        "positive_events": positives,
        "positive_samples": sampled_positive,
    }, problems


def explanation(row):
    high = row["sample_paid"]
    if row["positive_events"] and not row["positive_samples"] and not high:
        return "positive payouts between samples; none visible at samples"
    reasons = []
    if (row["sample_income"] > row["event_income"]) == high and row["sample_income"] != row["event_income"]:
        reasons.append("sampled income " + ("above" if high else "below") + " event income")
    if (row["sample_cost"] < row["block_cost"]) == high and row["sample_cost"] != row["block_cost"]:
        reasons.append("allocated cost " + ("below" if high else "above") + " per-block cost")
    if "rule_interval" in row and row["sample_cost"] != row["block_cost"]:
        reasons.append("pricing rule changed in this interval")
    return " and ".join(reasons)


def compare(row):
    for kind, other in (("cost", "block"), ("income", "event")):
        a, b = row["sample_" + kind], row[other + "_" + kind]
        row[kind + "_delta"] = None if a is None or b is None else a - b
    row["sample_paid"] = paid(row["sample_cost"], row["sample_income"])
    row["direct_paid"] = paid(row["block_cost"], row["event_income"])
    if None not in (row["sample_paid"], row["direct_paid"]) and row["sample_paid"] != row["direct_paid"]:
        row["disagreement"] = explanation(row)


def cost_rows(chain, net, draw, history, snapshots=None):
    estimated, direct, reasons, changes, evidence = fees(chain, net, draw, history, snapshots or {})
    changed = {window["start"] for window in changes}
    missing = defaultdict(Counter)
    rows = []
    for uid, e in draw:
        row = {"uid": uid, "registered": e, **evidence[e]}
        if previous(e) in changed:
            row["rule_interval"] = previous(e)
        if estimated.get(e) is None:
            missing["sample_cost"]["no usable interval counter increase or price weights"] += 1
        if e in reasons:
            missing["block_cost"][reasons[e]] += 1
        row["sample_cost"] = None if estimated.get(e) is None else estimated[e] / RAO
        row["block_cost"] = None if direct[e] is None else direct[e] / RAO
        row["cost_delta"] = (
            None if None in (estimated.get(e), direct[e]) else (estimated[e] - direct[e]) / RAO
        )
        rows.append(row)
    return {"results": rows, "pricing_rule_changes": changes, "missing": missing}


def check_income(chain, net, group, history, snapshots):
    subset = group["sample"][: income_count(net)]
    last, rates, before = steps(chain, net, subset, snapshots)
    print(net, "reading", len(before), "payout blocks", flush=True)
    found = records(chain, net, sorted(before))
    for position, row in zip(subset, group["results"][: income_count(net)], strict=True):
        income, problems = earnings(position, history, last, rates, before, found, net)
        for key in ("sample_income", "event_income"):
            if income[key] is not None:
                income[key] /= RAO
        row.update(income)
        for key, reason in problems.items():
            counts = group["missing"].setdefault(key, {})
            counts[reason] = counts.get(reason, 0) + 1
        compare(row)
    group["payout_blocks"] = len(before)
    group["income_summary"] = {
        "sample": len(subset),
        "verdict_pairs": sum(
            r.get("sample_paid") is not None and r.get("direct_paid") is not None for r in group["results"]
        ),
        "disagreements": sum("disagreement" in r for r in group["results"]),
    }


def fee_mismatch(estimate, direct):
    if estimate is None or direct is None:
        return None
    if direct == 0:
        return estimate != 0
    ratio = abs(estimate - direct) / direct
    return ratio > 0.01 and not math.isclose(ratio, 0.01, rel_tol=1e-12)


def fee_summary(report, rows):
    # Predeclared exception: two rule changes and turnover in one half-day.
    low, high = 9_763_201, 9_766_800
    exception, mismatches = [], []
    groups = {"sn3_exception": [], "rule_changed": [], "other": []}
    for net, row in rows:
        special = net == "3" and low <= row["registered"] <= high
        key = "sn3_exception" if special else "rule_changed" if "rule_interval" in row else "other"
        groups[key].append(row)
        estimate, direct = row["sample_cost"], row["block_cost"]
        outside = fee_mismatch(estimate, direct)
        row["relative_fee_error"] = (
            abs(estimate - direct) / direct if direct and estimate is not None else None
        )
        row["fee_check"] = (
            "separate"
            if special
            else "unknown" if outside is None else "mismatch" if outside else "within 1%"
        )
        if special or outside:
            item = {
                k: row[k] for k in ("uid", "registered", "sample_cost", "block_cost", "relative_fee_error")
            }
            (exception if special else mismatches).append({"subnet": int(net), **item})
    report["sn3_exception"] = {"from": low, "through": high, "positions": exception}
    report["fee_mismatches"] = mismatches
    report["fee_comparison"] = {}
    for label, selected in groups.items():
        deltas = [abs(r["cost_delta"]) for r in selected if r["cost_delta"] is not None]
        report["fee_comparison"][label] = {
            "sample": len(selected),
            "pairs": len(deltas),
            "max_absolute_error_tao": max(deltas, default=None),
            "mean_absolute_error_tao": sum(deltas) / len(deltas) if deltas else None,
        }


def summarize(report):
    rows = [(net, row) for net, group in report["subnets"].items() for row in group.get("results", [])]
    compared = sum(r.get("sample_paid") is not None and r.get("direct_paid") is not None for _, r in rows)
    different = [
        {"subnet": int(net), "uid": r["uid"], "registered": r["registered"], "reason": r["disagreement"]}
        for net, r in rows
        if "disagreement" in r
    ]
    fee_summary(report, rows)
    checked = sum("direct_paid" in r for _, r in rows)
    report.update(
        unit="TAO",
        delta="sample minus direct",
        costs=len(rows),
        cost_pairs=sum(r["cost_delta"] is not None for _, r in rows),
        incomes=checked,
        verdict_pairs=compared,
        unjudged=checked - compared,
        over_two_percent=50 * len(different) > compared if compared else None,
        disagreements=different,
        disagreement_fraction=len(different) / compared if compared else None,
    )


def run(chain, report, histories, out):
    report["method"] = {
        "baseline": "ee0db52",
        "pricing_definition": "81583f5",
        "fit": "Minimize the sum of absolute relative errors in the interval counter increase and closing Burn. "
        "Denominators are at least 1000 rao. Accept up to 1%, then rescale to the counter increase. "
        "Otherwise use the old rule and rescale. A proposed switch is not an observed block.",
        "scope": "Small income samples: five per subnet, ten on 67 and 105. Rates do not generalize to the network. "
        "The targeted SN3 fees are outside the random sample and all headline statistics.",
        "fee_threshold": "Absolute error over 1% of direct cost, or any nonzero estimate against zero. "
        "Only SN3 blocks 9763201-9766800 are reported separately; all verdict pairs still count.",
        "entry": "Use RegistrationsThisBlock or count BlockAtRegistration == e in the end state of e. "
        "Reverse the lock share using denominator 65535.",
        "rule_scope": "Compare the eligible checkpoints and sampled registration blocks e-1 and e. "
        "A change reversed between reads can be missed. Bounds do not identify the caller.",
        "rule_units": "MinBurn/MaxBurn in rao; BurnHalfLife in blocks; BurnIncreaseMult scaled by 2^64; "
        "CollateralLockShare scaled by 65535.",
        "income": "First 21600 blocks after entry; include the payout in a replacement block. "
        "Use the adjacent 3600-block samples for partial intervals, zero before entry, "
        "and the last observed payout through replacement. Direct income uses event-block pool prices.",
        "verdict": "Income >= gross fee. Unknown values are excluded from verdict pairs. "
        "An unchanged counter alone does not prove a free registration.",
    }
    if report.get("stage") == "complete":
        return
    report["stage"] = "checking fees"
    save(out, report)
    snapshots = checkpoints(chain, histories[NETS[0]])
    for net in NETS:
        group = report["subnets"][str(net)]
        if "results" in group:
            continue
        group.update(cost_rows(chain, net, group["sample"], histories[net], snapshots))
        summarize(report)
        save(out, report)
        print(net, "fees", len(group["results"]), "missing", dict(group["missing"]), flush=True)
    extra = report["targeted"]
    if "results" not in extra:
        extra.update(cost_rows(chain, 3, extra["sample"], histories[3], snapshots))
        extra["pricing_rule_changes"] = [
            w for w in extra["pricing_rule_changes"] if w["start"] in EXTRA_INTERVALS
        ]
        separate = {}
        fee_summary(separate, [("3", row) for row in extra["results"]])
        extra.update({k: separate[k] for k in ("fee_mismatches", "fee_comparison")})
    report["stage"] = "checking payouts"
    save(out, report)
    for net in NETS:
        group = report["subnets"][str(net)]
        if "income_summary" in group:
            continue
        check_income(chain, net, group, histories[net], snapshots)
        summarize(report)
        save(out, report)
        print("verdict pairs", report["verdict_pairs"], "disagreements", report["disagreements"], flush=True)
    report["stage"] = "complete"
    save(out, report)


def outcome(cost, income):
    if cost is None or income is None:
        return None
    if not income:
        return "no_pay_observed"
    return "paid_back" if income >= cost else "some_pay_below_cost"


def identity(net, row):
    return {"subnet": net, "uid": row["uid"], "registered": row["registered"]}


def saved_fees(rows, prices):
    found = within = 0
    errors, mismatches, unknown = [], [], []
    for net, row in rows:
        item = identity(net, row)
        key = net, row["uid"], row["registered"]
        if key not in prices:
            unknown.append({**item, "reason": "not found"})
            continue
        found += 1
        cost, direct = prices[key], row["block_cost"]
        if cost is None or direct is None:
            unknown.append({**item, "reason": "unknown price" if cost is None else "unknown block cost"})
            continue
        estimate = cost / RAO
        relative = abs(estimate - direct) / direct if direct else None
        if relative is not None:
            errors.append(relative)
        if fee_mismatch(estimate, direct):
            mismatches.append(
                {**item, "saved_cost": estimate, "block_cost": direct, "relative_error": relative}
            )
        else:
            within += 1
    return {
        "sample": len(rows),
        "found": found,
        "within_one_percent": within,
        "max_relative_error": max(errors, default=None),
        "mismatches": mismatches,
        "unknown": unknown,
    }


def supplement(report, kept):
    """Add two offline comparisons without rewriting any prespecified results."""
    if report.get("stage") != "complete" or not kept.some:
        raise ValueError("need a complete recheck and a readable saved product snapshot")
    rows = [(int(net), r) for net, g in report["subnets"].items() for r in g["results"]]
    targeted_rows = [(3, r) for r in report["targeted"]["results"]]
    prices = {(net, one.uid, one.entered): one.cost for net, group in kept.some.items() for one in group}
    report["saved_prices"] = {
        "source": "web/newcomers.json.gz",
        "first": kept.first,
        "last": kept.block,
        "method": "Match subnet, UID and entry block. Convert saved rao to TAO. Relative errors use positive block costs only. Against zero, only zero matches. Product lifetime income is not compared.",
        "random": saved_fees(rows, prices),
        "targeted": saved_fees(targeted_rows, prices),
    }
    outcomes, different = [], []
    compared = 0
    for net, row in rows:
        if "direct_paid" not in row:
            continue
        sample = outcome(row["sample_cost"], row["sample_income"])
        direct = outcome(row["block_cost"], row["event_income"])
        item = {**identity(net, row), "sample": sample, "direct": direct}
        outcomes.append(item)
        if None not in (sample, direct):
            compared += 1
            if sample != direct:
                different.append(item)
    report["product_verdicts"] = {
        "method": "Apply the product rule to both three-day measurements. Positive pay at or above cost pays back. Positive pay below cost is separate. Zero income means no pay observed, even at zero cost. The original >= rule counts zero against zero as paid back and still determines over_two_percent.",
        "pairs": compared,
        "unjudged": len(outcomes) - compared,
        "disagreements": different,
        "results": outcomes,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--last", type=int)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--offline-product",
        action="store_true",
        help="compare a completed report with saved product data without any RPC",
    )
    args = parser.parse_args()
    if args.offline_product:
        if args.last is not None:
            parser.error("--offline-product uses the report's existing window")
        from web.newcomers import brought

        report = json.loads(args.out.read_text(encoding="utf-8"))
        supplement(report, brought())
        save(args.out, report)
        sys.exit(0)
    archive = Archive(node(HISTORY))
    last = args.last if args.last is not None else _until(archive.ask, None)[0] // STEP * STEP
    if last % STEP or last < 30 * DAY:
        parser.error("the last block must be a multiple of 3600 covering a full month")
    report, histories = select(archive, last, args.out)
    run(archive, report, histories, args.out)
