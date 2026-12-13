"""Pull and summarise adjudicator feedback from a Tabbycat tab (CA team API token required).

    export TABBYCAT_TOKEN=...   # Tabbycat: change-password page, "API Token"
    python3 feedback.py https://host/slug --out report/
    python3 feedback.py --raw report/raw.json --out report/     # rerun without the network

Read-only: only GET requests are made.
"""
import argparse, csv, json, os, re, statistics as st, sys, urllib.request
from collections import defaultdict
from urllib.parse import urlparse


def api_base(url):
    u = urlparse(url.strip())
    parts = [p for p in u.path.split("/") if p]
    if u.scheme != "https" and u.hostname not in ("localhost", "127.0.0.1"):
        sys.exit("Refusing to send the token over plain http")
    if not parts:
        sys.exit("Give the tournament URL, e.g. https://host/slug")
    return f"{u.scheme}://{u.netloc}/api/v1/tournaments/{parts[0]}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # never forward the token elsewhere
        return None


def pull(base, token):
    opener = urllib.request.build_opener(NoRedirect)
    origin = urlparse(base).netloc

    def get(url, optional=False):
        u = urlparse(url)
        if u.netloc != origin:
            url = u._replace(netloc=origin, scheme=urlparse(base).scheme).geturl()
        req = urllib.request.Request(url, headers={"Authorization": f"Token {token}", "Accept": "application/json",
                                                   "User-Agent": "tab-feedback-script"})
        try:
            with opener.open(req, timeout=60) as r:
                return json.load(r)
        except Exception as e:
            if optional:
                return []
            sys.exit(f"GET {url} failed: {e}\n401/403 means the token is wrong or lacks feedback permission.")

    raw = {k: get(f"{base}/{p}") for k, p in (("feedback", "feedback"), ("questions", "feedback-questions"),
                                              ("adjudicators", "adjudicators"), ("teams", "teams"), ("rounds", "rounds"))}
    raw["debates"] = []
    for r in raw["rounds"]:
        for d in get(r["_links"]["pairing"], optional=True):
            d["round_seq"], d["round_name"], d["stage"] = r["seq"], r.get("abbreviation") or r.get("name"), r["stage"]
            d["ballots"] = get(d["url"] + "/ballots", optional=True)
            raw["debates"].append(d)
    return raw


def tail(url):
    return str(url or "").rstrip("/").rsplit("/", 1)[-1]


def analyse(raw, outlier=2.0, min_n=3):
    adjs = {tail(a["url"]): a.get("name") or f"Adjudicator {tail(a['url'])}" for a in raw["adjudicators"]}
    teams = {tail(t["url"]): t.get("short_name") or t.get("long_name") or tail(t["url"]) for t in raw["teams"]}
    qtext = {tail(q["url"]): (q.get("name") or q.get("text") or q.get("reference")) for q in raw["questions"]}
    debates = {tail(d["url"]): d for d in raw["debates"]}

    latest = {}
    for f in raw["feedback"]:
        if not f.get("confirmed", True):
            continue
        key = (tail(f["adjudicator"]), f.get("source"), tail(f["debate"]))
        if key not in latest or f.get("version", 0) > latest[key].get("version", 0):
            latest[key] = f

    rows = []
    for (target, source, did), f in latest.items():
        d = debates.get(did, {})
        panel = d.get("adjudicators") or {}

        def role(a):
            if tail(panel.get("chair")) == a:
                return "chair"
            for field, name in (("panellists", "panellist"), ("trainees", "trainee")):
                if a in [tail(x) for x in panel.get(field) or []]:
                    return name
            return "unknown"

        from_team = "/teams/" in str(source)
        sid = tail(source)
        placing = None
        live = [b for b in d.get("ballots") or [] if not b.get("discarded") and b.get("confirmed", True)]
        if from_team and live:
            for sheet in max(live, key=lambda b: b.get("version", 0))["result"]["sheets"]:
                for t in sheet["teams"]:
                    if tail(t["team"]) == sid:
                        if t.get("points") is not None and len(sheet["teams"]) == 4:
                            placing = ["4th", "3rd", "2nd", "1st"][t["points"]]
                        elif t.get("win") is not None:
                            placing = "won" if t["win"] else "lost"
        rows.append({
            "adj": target, "debate": did, "round": d.get("round_name", "?"), "seq": d.get("round_seq", 0),
            "target_role": role(target), "source_id": ("T" if from_team else "A") + sid,
            "source_type": "team" if from_team else role(sid),
            "source": (teams if from_team else adjs).get(sid, sid), "source_placing": placing,
            "score": float(f["score"]), "ignored": bool(f.get("ignored")),
            "answers": {qtext.get(tail(a["question"]), tail(a["question"])): a["answer"] for a in f.get("answers") or []}})

    used = [r for r in rows if not r["ignored"]]
    if not used:
        return rows, [], adjs
    overall = st.mean(r["score"] for r in used)

    by_source = defaultdict(list)
    for r in used:
        by_source[r["source_id"]].append(r)
    for r in rows:
        # Source leniency, measured on its OTHER feedback and shrunk toward zero when there is little of it.
        other = [x["score"] - overall for x in by_source[r["source_id"]] if x is not r]
        r["source_leniency"] = sum(other) / (len(other) + 3)
        r["adjusted"] = r["score"] - r["source_leniency"]
    by_room = defaultdict(list)
    for r in used:
        by_room[(r["adj"], r["debate"])].append(r)
    for r in rows:
        peers = [x for x in by_room[(r["adj"], r["debate"])] if x is not r]
        flags = []
        r["peer_median"] = st.median(x["adjusted"] for x in peers) if peers else None
        if len(peers) >= 2 and abs(r["adjusted"] - r["peer_median"]) >= outlier:
            flags.append("outlier-high" if r["adjusted"] > r["peer_median"] else "outlier-low")
        if "outlier-low" in flags and r["source_placing"] in ("4th", "3rd", "lost"):
            flags.append("low-placed-source")
        if "outlier-high" in flags and r["source_placing"] in ("1st", "won"):
            flags.append("winning-source")
        mine = [x["score"] for x in by_source[r["source_id"]]]
        if len(mine) >= 4 and len(set(mine)) == 1:
            flags.append("source-always-same-score")
        if r["ignored"]:
            flags.append("ignored-on-tab")
        r["flags"] = flags

    summary = []
    for a in sorted({r["adj"] for r in used}):
        mine = [r for r in used if r["adj"] == a]
        mean = lambda xs: round(st.mean(xs), 2) if xs else ""
        kept = [r for r in mine if not any(f.startswith("outlier") for f in r["flags"])]
        per_round = defaultdict(list)
        for r in mine:
            per_round[r["seq"]].append(r["adjusted"])
        seqs = sorted(per_round)
        half = len(seqs) // 2
        summary.append({
            "adj": a, "name": adjs.get(a, a), "n": len(mine), "rooms": len({r["debate"] for r in mine}),
            "raw_mean": mean([r["score"] for r in mine]), "adjusted_mean": mean([r["adjusted"] for r in mine]),
            "without_outliers": mean([r["adjusted"] for r in kept]),
            "from_teams": mean([r["adjusted"] for r in mine if r["source_type"] == "team"]),
            "from_adjudicators": mean([r["adjusted"] for r in mine if r["source_type"] != "team"]),
            "as_chair": mean([r["adjusted"] for r in mine if r["target_role"] == "chair"]),
            "trend": round(st.mean(st.mean(per_round[s]) for s in seqs[half:]) -
                           st.mean(st.mean(per_round[s]) for s in seqs[:half]), 2) if half else "",
            "outliers": sum(any(f.startswith("outlier") for f in r["flags"]) for r in mine),
            "evidence": "thin" if len(mine) < min_n else "ok"})
    summary.sort(key=lambda s: -s["adjusted_mean"])
    return rows, summary, adjs


def pseudonymiser(raw):
    """Replace every participant and team name with a code, including inside comments."""
    mapping = {}
    for prefix, items in (("ADJ", raw["adjudicators"]), ("TEAM", raw["teams"])):
        for i, x in enumerate(items, 1):
            code = f"{prefix}{i:03d}"
            names = [x.get(k) for k in ("name", "short_name", "long_name", "code_name")]
            names += [s.get("name") for s in x.get("speakers") or [] if isinstance(s, dict)]
            for n in filter(None, names):
                mapping[n] = code
                for part in n.split():
                    if prefix == "ADJ" and len(part) > 2:
                        mapping.setdefault(part, code)
    if not mapping:
        return (lambda s: s), {}
    pattern = re.compile(r"(?<!\w)(" + "|".join(re.escape(n) for n in sorted(mapping, key=len, reverse=True)) + r")(?!\w)", re.I)
    lower = {k.lower(): v for k, v in mapping.items()}
    return (lambda s: pattern.sub(lambda m: lower[m.group(1).lower()], s) if isinstance(s, str) else s), mapping


def write(raw, rows, summary, out, names):
    code, mapping = pseudonymiser(raw)
    show = (lambda s: s) if names else code
    os.makedirs(out, exist_ok=True)
    cols = list(summary[0]) if summary else ["name"]
    with open(os.path.join(out, "summary.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows([dict(s, name=show(s["name"])) for s in summary])
    adj_names = {tail(a["url"]): a.get("name") or "" for a in raw["adjudicators"]}
    with open(os.path.join(out, "entries.jsonl"), "w", encoding="utf-8") as f:
        for r in sorted(rows, key=lambda r: (r["adj"], r["seq"])):
            f.write(json.dumps({
                "about": show(adj_names.get(r["adj"], r["adj"])), "about_role": r["target_role"], "round": r["round"],
                "from": show(r["source"]), "from_type": r["source_type"], "from_placing": r["source_placing"],
                "score": r["score"], "adjusted": round(r.get("adjusted", r["score"]), 2),
                "peer_median": r.get("peer_median"), "flags": r.get("flags", []),
                "answers": {k: show(v) for k, v in r["answers"].items()}}, ensure_ascii=False) + "\n")
    with open(os.path.join(out, "name_key.json"), "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url", nargs="?")
    ap.add_argument("--raw", help="reuse a saved raw.json")
    ap.add_argument("--out", default="feedback-report")
    ap.add_argument("--outlier", type=float, default=2.0, help="gap from the room's other feedback, in score points")
    ap.add_argument("--min-n", type=int, default=3)
    ap.add_argument("--names", action="store_true", help="write real names instead of codes")
    a = ap.parse_args()
    os.umask(0o077)
    os.makedirs(a.out, exist_ok=True)
    if a.raw:
        with open(a.raw, encoding="utf-8") as f:
            raw = json.load(f)
    else:
        token = os.environ.get("TABBYCAT_TOKEN")
        if not token or not a.url:
            sys.exit("Need a tournament URL and TABBYCAT_TOKEN in the environment (or --raw).")
        raw = pull(api_base(a.url), token)
        with open(os.path.join(a.out, "raw.json"), "w", encoding="utf-8") as f:
            json.dump(raw, f)
    rows, summary, _ = analyse(raw, a.outlier, a.min_n)
    write(raw, rows, summary, a.out, a.names)
    print(f"{len(rows)} feedback entries, {len(summary)} adjudicators, "
          f"{sum(bool(r.get('flags')) for r in rows)} flagged. Written to {a.out}/")


if __name__ == "__main__":
    main()
