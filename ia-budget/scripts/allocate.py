"""Recommend IA funding offers. Deterministic: same input, same output.

    python3 allocate.py ias.csv --budget 12000 --rounds 9 --out offers.csv

ias.csv columns: name, min_funding, optimal_funding, rounds_available, ca_rating, cv_score
(optional: status = must | exclude). A blank min_funding is an error: enter 0 for no ask.
All money must be in one currency; convert first.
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


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    out = []
    for line, r in enumerate(rows, 2):
        if not (r.get("name") or "").strip():
            continue
        p = {"name": r["name"].strip(), "status": (r.get("status") or "").strip().lower()}
        for k in ("min_funding", "optimal_funding", "rounds_available", "ca_rating", "cv_score"):
            p[k] = number(r, k, line)
        p["min"] = math.ceil(p["min_funding"])
        p["opt"] = max(p["min"], math.ceil(p["optimal_funding"]))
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
    people = load(a.ias)
    if len({p["name"] for p in people}) != len(people):
        sys.exit("Duplicate names in the input. Merge the rows first.")
    priority(people, a.rounds, a.ca_weight, a.ca_max, a.cv_max)
    offers, left = allocate(people, a.budget, a.mode, a.reserve, a.min_rounds)
    lowest = min((p["priority"] for p in people if p["name"] in offers and p["status"] != "must"), default=1.1)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rank", "name", "offer", "min", "optimal", "rounds", "ca_rating", "cv_score", "priority", "note"])
        for i, p in enumerate(sorted(people, key=lambda p: (-p["priority"], p["name"])), 1):
            w.writerow([i, p["name"], offers.get(p["name"], 0), p["min"], p["opt"], p["rounds_available"],
                        p["ca_rating"], p["cv_score"], round(p["priority"], 3),
                        reason(p, offers, left, a.min_rounds, lowest)])
    spent = sum(offers.values())
    print(f"mode={a.mode}  funded {len(offers)} of {len(people)}  offered {spent} of {a.budget:g}  "
          f"unspent (excl. reserve) {left}  reserve {int(a.budget) - int(a.budget * (1 - a.reserve))}")
    other = "value" if a.mode == "ranked" else "ranked"
    alt, _ = allocate(people, a.budget, other, a.reserve, a.min_rounds)
    if set(alt) != set(offers):
        print(f"'{other}' mode would instead add {sorted(set(alt) - set(offers))} and drop {sorted(set(offers) - set(alt))}")


if __name__ == "__main__":
    main()
