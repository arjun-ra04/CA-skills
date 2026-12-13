"""Recommend IA funding offers. Deterministic: same input, same output.

    python3 allocate.py ias.csv --budget 12000 --rounds 9 --out offers.csv

    python3 allocate.py ias.csv --budget 1000 --rounds 9 --currency USD --rate EUR=1.08 --per-round-count 5

ias.csv columns: name, min_funding, optimal_funding, rounds_available, ca_rating, cv_score
optional:        status   = must | exclude
                 currency = code of the ask, e.g. EUR (blank = the budget's currency)
                 basis    = total | per_round (blank = total)
A blank min_funding is an error: enter 0 for no ask.
--rate EUR=1.08 means 1 EUR is 1.08 of the budget currency. Rates are never looked up or guessed.
Offers are in the budget currency, rounded up from each converted ask.
"""
import argparse, csv, math, sys


def number(row, key, line):
    raw = (row.get(key) or "").strip().replace(",", "")
    try:
        v = float(raw)
    except ValueError:
        sys.exit(f"Line {line} ({row.get('name')}): {key} is '{raw}', expected a number")
    if v < 0 or not math.isfinite(v):
        sys.exit(f"Line {line} ({row.get('name')}): {key} cannot be {raw}")
    return v


def parse_rates(items, currency):
    rates = {}
    for item in items or []:
        code, _, value = item.partition("=")
        try:
            rate = float(value)
        except ValueError:
            rate = 0
        if not code.strip() or not (rate > 0 and math.isfinite(rate)):
            sys.exit(f"--rate '{item}' should look like EUR=1.08")
        rates[code.strip().upper()] = rate
    if currency:
        rates[currency.upper()] = 1.0
    elif rates:
        sys.exit("--rate needs --currency (the currency of the budget)")
    return rates


def whole(amount):
    return math.ceil(round(amount, 6))  # round first so float noise cannot add a unit


def load(path, rates=None, currency=None, per_round_count=None):
    rates, currency = rates or {}, (currency or "").upper()
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    out = []
    for line, r in enumerate(rows, 2):
        if not (r.get("name") or "").strip():
            continue
        p = {"name": r["name"].strip(), "status": (r.get("status") or "").strip().lower()}
        for k in ("min_funding", "optimal_funding", "rounds_available", "ca_rating", "cv_score"):
            p[k] = number(r, k, line)
        code = (r.get("currency") or "").strip().upper() or currency
        basis = (r.get("basis") or "").strip().lower().replace(" ", "_") or "total"
        if code != currency and not currency:
            sys.exit(f"Line {line} ({p['name']}): ask is in {code}, so give --currency and --rate")
        if code != currency and code not in rates:
            sys.exit(f"Line {line} ({p['name']}): no rate for {code}. Add --rate {code}=<{currency} per 1 {code}>")
        if basis not in ("total", "per_round"):
            sys.exit(f"Line {line} ({p['name']}): basis is '{basis}', expected total or per_round")
        if basis == "per_round" and not per_round_count:
            sys.exit(f"Line {line} ({p['name']}): per-round ask, so give --per-round-count")
        rate = rates.get(code, 1.0)
        factor = rate * (per_round_count if basis == "per_round" else 1)
        p.update(currency=code, basis=basis, rate=rate)
        p["min"] = whole(p["min_funding"] * factor)
        p["opt"] = max(p["min"], whole(p["optimal_funding"] * factor))
        out.append(p)
    return out


def priority(people, rounds, ca_weight, ca_max, cv_max):
    for p in people:
        if p["rounds_available"] > rounds or p["ca_rating"] > ca_max or p["cv_score"] > cv_max:
            sys.exit(f"{p['name']}: rounds, rating or CV score is above its maximum")
        p["quality"] = ca_weight * p["ca_rating"] / ca_max + (1 - ca_weight) * p["cv_score"] / cv_max
        p["priority"] = p["quality"] * p["rounds_available"] / rounds


def ranked(cands, money):
    """Down the list by priority; fund the minimum ask if it still fits."""
    chosen = []
    for p in sorted(cands, key=lambda p: (-p["priority"], p["min"], p["name"])):
        if p["min"] <= money:
            chosen.append(p)
            money -= p["min"]
    return chosen


def best_value(cands, money):
    """0/1 knapsack: the set with the highest total priority that fits the budget."""
    step = max(1, money // 20000)
    cap = money // step
    best, pick = [0.0] * (cap + 1), []
    for p in cands:
        w = math.ceil(p["min"] / step)
        took = bytearray(cap + 1)
        for c in range(cap, w - 1, -1):
            if best[c - w] + p["priority"] > best[c] + 1e-12:
                best[c], took[c] = best[c - w] + p["priority"], 1
        pick.append((w, took))
    chosen, c = [], cap
    for p, (w, took) in zip(reversed(cands), reversed(pick)):
        if took[c]:
            chosen.append(p)
            c -= w
    return chosen


def allocate(people, budget, mode="ranked", reserve=0.0, min_rounds=0):
    spendable = int(budget * (1 - reserve))
    must = [p for p in people if p["status"] == "must"]
    cost = sum(p["min"] for p in must)
    if cost > spendable:
        sys.exit(f"Must-fund minimums ({cost}) exceed the spendable budget ({spendable})")
    cands = [p for p in people if p["status"] not in ("must", "exclude") and p["rounds_available"] >= max(min_rounds, 1)]
    chosen = must + (ranked if mode == "ranked" else best_value)(cands, spendable - cost)
    offers = {p["name"]: p["min"] for p in chosen}
    left = spendable - sum(offers.values())
    for p in sorted(chosen, key=lambda p: (-p["priority"], p["name"])):  # top up toward optimal
        extra = min(left, p["opt"] - p["min"])
        offers[p["name"]] += extra
        left -= extra
    return offers, left


def reason(p, offers, spendable_left, min_rounds, lowest_funded):
    if p["name"] in offers:
        o = offers[p["name"]]
        level = "optimal" if o >= p["opt"] else "minimum" if o == p["min"] else "between minimum and optimal"
        return ("CA must-fund; " if p["status"] == "must" else "") + level
    if p["status"] == "exclude":
        return "excluded by CA"
    if p["rounds_available"] < max(min_rounds, 1):
        return "not enough rounds available"
    if p["priority"] > lowest_funded:
        return f"REVIEW: outranks a funded IA but minimum ask {p['min']} does not fit"
    return "below the funding line"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ias")
    ap.add_argument("--budget", type=float, required=True)
    ap.add_argument("--rounds", type=float, required=True, help="rounds in the tournament")
    ap.add_argument("--currency", help="currency of the budget, e.g. USD")
    ap.add_argument("--rate", action="append", metavar="CODE=N", help="1 CODE in budget currency; repeatable")
    ap.add_argument("--per-round-count", type=float, help="rounds to multiply per-round asks by")
    ap.add_argument("--mode", choices=["ranked", "value"], default="ranked")
    ap.add_argument("--ca-weight", type=float, default=0.7, help="weight of CA rating against CV score (0-1)")
    ap.add_argument("--ca-max", type=float, default=10)
    ap.add_argument("--cv-max", type=float, default=10)
    ap.add_argument("--reserve", type=float, default=0.0, help="fraction held back, e.g. 0.1")
    ap.add_argument("--min-rounds", type=float, default=0)
    ap.add_argument("--out", default="offers.csv")
    a = ap.parse_args()
    if not (0 <= a.ca_weight <= 1 and 0 <= a.reserve < 1 and a.budget >= 0 and a.rounds > 0):
        sys.exit("--ca-weight must be 0-1, --reserve 0-1, --budget >= 0, --rounds > 0")
    if a.per_round_count is not None and not a.per_round_count > 0:
        sys.exit("--per-round-count must be above 0")
    people = load(a.ias, parse_rates(a.rate, a.currency), a.currency, a.per_round_count)
    if len({p["name"] for p in people}) != len(people):
        sys.exit("Duplicate names in the input. Merge the rows first.")
    priority(people, a.rounds, a.ca_weight, a.ca_max, a.cv_max)
    offers, left = allocate(people, a.budget, a.mode, a.reserve, a.min_rounds)
    lowest = min((p["priority"] for p in people if p["name"] in offers and p["status"] != "must"), default=1.1)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rank", "name", "offer", "min", "optimal", "rounds", "ca_rating", "cv_score", "priority", "note",
                    "asked_min", "asked_optimal", "asked_currency", "asked_basis", "rate"])
        for i, p in enumerate(sorted(people, key=lambda p: (-p["priority"], p["name"])), 1):
            w.writerow([i, p["name"], offers.get(p["name"], 0), p["min"], p["opt"], p["rounds_available"],
                        p["ca_rating"], p["cv_score"], round(p["priority"], 3),
                        reason(p, offers, left, a.min_rounds, lowest),
                        p["min_funding"], p["optimal_funding"], p["currency"], p["basis"], p["rate"]])
    spent = sum(offers.values())
    print(f"mode={a.mode}  funded {len(offers)} of {len(people)}  offered {spent} of {a.budget:g}  "
          f"unspent (excl. reserve) {left}  reserve {int(a.budget) - int(a.budget * (1 - a.reserve))}")
    other = "value" if a.mode == "ranked" else "ranked"
    alt, _ = allocate(people, a.budget, other, a.reserve, a.min_rounds)
    if set(alt) != set(offers):
        print(f"'{other}' mode would instead add {sorted(set(alt) - set(offers))} and drop {sorted(set(offers) - set(alt))}")


if __name__ == "__main__":
    main()
