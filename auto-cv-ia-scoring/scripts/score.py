"""Auto CV speaking (S), judging (J) and combined (C) scores for a list of IA applicants.

    python3 score.py applicants.csv --out results/          # only the tabs each applicant listed
    python3 score.py applicants.csv --out results/ --full   # every tab on the List of Tournaments

applicants.csv columns:
  name      applicant's name
  variants  other spellings used on tabs, ';'-separated (optional)
  tabs      tab URLs or sheet tournament names the applicant listed, ';'-separated (optional).
            By default an applicant is scored ONLY on these tabs. With --full every tab is searched,
            except that a one-word name (just a first name) still only counts on these.

Method: Andrew Chen's "Auto Debating CVs: How It Works" (v1.8), BP-version defaults. Public API only.
"""
import argparse, ast, concurrent.futures as cf, csv, hashlib, html, io, json, os, re, statistics as st, threading
import unicodedata, urllib.error, urllib.request
from urllib.parse import urlparse

import autocv

SHEET_ID = "167zz_2rI83PXN_oZkIG5fuvVuKxnVtuNL6v0F_8hKJE"  # Andrew Chen's "List of Tournaments (Main)"
UA = {"User-Agent": "tab-research-script", "Accept": "application/json"}
CACHE = None


def fetch(url, as_json=True):
    """Cached GET. Closed or missing pages are remembered; timeouts and server errors are retried next run."""
    path = os.path.join(CACHE, hashlib.md5(url.encode()).hexdigest() + (".json" if as_json else ".txt"))
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f) if as_json else f.read()
    if os.path.exists(path + ".gone"):
        return None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
            body = r.read().decode("utf-8", "replace")
        data = json.loads(body) if as_json else body
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404, 410):
            open(path + ".gone", "w").close()
        return None
    except Exception:
        return None
    tmp = f"{path}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(body)
    os.replace(tmp, path)
    return data


def listing(url):
    x = fetch(url)
    return x if isinstance(x, list) else None


def clean(name):
    """Normalise a tab name: drop nicknames in quotes, brackets, digits, accents and emoji."""
    n = re.sub(r'["“”«»].*?["“”«»]|\'\'.*?\'\'', " ", name or "")
    n = re.sub(r"\(.*?\)", " ", n)
    n = re.sub(r"(?<![^\W\d_])['‘][^'‘’]{2,}['’](?![^\W\d_])", " ", n)
    n = unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", "", n)).strip()


def name_key(name):
    """Matching key: spacing is ignored, so 'Mary Jane Doe' and 'Maryjane Doe' match."""
    return clean(name).replace(" ", "")


def api_base(tab_url):
    u = urlparse((tab_url or "").strip())
    parts = [p for p in u.path.split("/") if p]
    return f"{u.scheme}://{u.netloc}/api/v1/tournaments/{parts[0]}" if u.netloc and parts else None


def load_sheet(path):
    if path:
        with open(path, encoding="utf-8") as f:
            return list(csv.DictReader(f))
    text = fetch(f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=csv&sheet=List", as_json=False)
    if not text:
        raise SystemExit("Could not download the List of Tournaments sheet. Pass --sheet with a CSV export.")
    return list(csv.DictReader(io.StringIO(text)))


def load_applicants(path):
    """{normalised name variant: (applicant, set of listed tabs)}, and applicant -> listed tabs."""
    split = lambda s: [x.strip() for x in (s or "").split(";") if x.strip()]
    keys, listed = {}, {}
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            name = (row.get("name") or "").strip()
            if not name:
                continue
            listed[name] = split(row.get("tabs"))
            for v in [name] + split(row.get("variants")):
                k = name_key(v)
                if not k:
                    continue
                if k in keys and keys[k] != name:
                    raise SystemExit(f"Name '{v}' is claimed by both {keys[k]} and {name}. Fix applicants.csv.")
                keys[k] = name
    return keys, listed


def on_listed_tab(row, listed):
    base = api_base(row["home_url"])
    return any(t.lower() == row["tournament"].lower() or (base and api_base(t) == base) for t in listed)


def match(person, row, keys, listed, full=False):
    shown = clean(person.get("name"))
    who = keys.get(shown.replace(" ", ""))
    if who and (not full or " " not in shown) and not on_listed_tab(row, listed[who]):
        return None
    return who


def won_final(ballot, team):
    """True if a majority of the score sheets give the team the win (voting panels have several)."""
    votes = [bool(t.get("win") or t.get("points") == 3)
             for sheet in ballot["result"]["sheets"] for t in sheet["teams"] if t["team"] == team]
    return sum(votes) * 2 > len(votes)


def concurrent_offset(category):
    """Steps down for Gold / Silver / Bronze / Plastic finals, or None for an ordinary category."""
    c = (category or "").lower()
    return next((v for k, v in (("gold", 0), ("silver", 1), ("bronze", 2), ("plastic", 2)) if k in c), None)


def long_category(category):
    c = (category or "").strip()
    return {"english as a second language": "ESL", "english as a foreign language": "EFL"}.get(c.lower(), c)


# ---------------------------------------------------------------- speaking

def speaking(row, base, keys, listed, full):
    sp = listing(base + "/speakers")
    if sp is None:
        return "speakers unavailable", []
    hits = [(s, w) for s in sp if (w := match(s, row, keys, listed, full))]
    if not hits:
        return None, []
    rounds = listing(base + "/rounds")
    standings = listing(base + "/speakers/standings/rounds")
    if rounds is None or standings is None:
        return "rounds or speaker standings unavailable", []
    prelim = {r["url"] for r in rounds if r["stage"] == "P"}
    pool = {}
    for x in standings:
        sc = [s["score"] for rr in x["rounds"] if rr["round"] in prelim for s in rr["speeches"]
              if not s.get("ghost") and s.get("score") is not None and s.get("position", 0) <= 3]
        if sc:
            pool[x["speaker"]] = sc
    need = -(-len(prelim) // 2)
    elig = {k: st.mean(v) for k, v in pool.items() if len(v) >= need}
    trank = {}
    for i, x in enumerate(listing(base + "/teams/standings") or []):
        rk = x.get("rank")
        rk = rk.get("rank") if isinstance(rk, dict) else rk
        trank[x["team"]] = rk or i + 1
    cats = {c["url"]: c["name"] for c in listing(base + "/break-categories") or []}
    elims = sorted([r for r in rounds if r["stage"] == "E"], key=lambda r: r["seq"])
    reach, debate = {}, {}
    for r in elims:
        for d in listing(r["_links"]["pairing"]) or []:
            for t in d.get("teams", []):
                reach[t.get("team")], debate[t.get("team")] = r, d
    fmt, cls = row["format"], row["speaking_class"]
    tpool = int(row.get("no_teams2") or 0) or len(trank)
    spool = int(row.get("no_speakers2") or 0) or len(elig)
    wsdc = bool(re.match(r"^WSDC \d{4}", row["tournament"]))
    out = []
    for s, who in hits:
        mine, team = pool.get(s["url"], []), s.get("team")
        full = len(mine) >= need and bool(mine)
        avg = st.mean(mine) if mine else None
        mates = [st.mean(pool[x["url"]]) for x in sp
                 if x.get("team") == team and x["url"] != s["url"] and len(pool.get(x["url"], [])) >= need and x["url"] in pool]
        proam = autocv.proam_status(avg, mates, fmt) if full else ""
        srank = 1 + sum(v > avg + 1e-9 for v in elig.values()) if full else None
        stage = cat = ocls = None
        r = reach.get(team)
        if r:
            cat = cats.get(r.get("break_category"), "Open")
            names = [x["name"] for x in elims if x.get("break_category") == r.get("break_category")]
            won = False
            if r["name"] == names[-1]:
                ballots = fetch(debate[team]["url"] + "/ballots")
                live = [b for b in ballots or [] if not b.get("discarded")] if isinstance(ballots, list) else []
                if live:
                    b = max(live, key=lambda b: b.get("version", 0))
                    won = won_final(b, team)
            stage = autocv.outround_stage(names, r["name"], won)
            offset = concurrent_offset(cat)
            if offset is not None:
                # Gold counts as the Open final; Silver as a semi, Bronze and Plastic as a quarter.
                if offset:
                    stage = offset + 1 + (len(names) - 1 - names.index(r["name"]))
                cat = "Open"
            elif cat.lower() != "open":
                cat = long_category(cat)
                ocls = autocv.category_class(row, cat)
        ach = autocv.achievements(
            cls=cls, fmt=fmt, is_prm=row.get("is_premier_regional_major") == "TRUE",
            team_rank=trank.get(team) if team else None, team_pool=tpool, speaker_rank=srank, speaker_pool=spool,
            outround_category=cat, outround_class=ocls, outround_stage_idx=stage, proam=proam)
        for a in ach:
            if wsdc:
                a["points"] = max(0, round(a["points"] - 0.8, 2))
        out.append((who, s["name"], ach))
    return None, out


# ---------------------------------------------------------------- judging

JCLASSES = ["J-WUDC", "J-AAA+", "J-AAA", "J-AA+", "J-AA", "J-A+", "J-A", "J-B", "J-C", "J-D", "J-E"]
JUDGE = {"J-WUDC": [9.4, 8.2, 7.4, 6.6, 6.2]}
CHAIR = {"J-WUDC": [10.2, 9.8, 9.0, 8.2, 7.8]}
for _c, _j, _ch in zip(JCLASSES[1:], [9.0, 8.6, 8.2, 7.8, 7.4, 7.0, 6.2, 5.4, 4.6, 3.8],
                       [9.8, 9.4, 9.0, 8.6, 8.2, 7.8, 7.0, 6.2, 5.4, 4.6]):
    JUDGE[_c] = [_j] + [round(_j - 0.8 * k, 2) for k in range(1, 5)]
    CHAIR[_c] = [_ch, round(_ch - .4, 2), round(_ch - .8, 2), round(_ch - 1.6, 2), round(_ch - 2.4, 2)]
JUDGE["J-AAA+"] = [9.0, 8.2, 7.4, 6.6, 5.8]
CHAIR["J-AAA+"] = [9.8, 9.4, 9.0, 8.2, 7.4]
STAGES = ["GF", "SF", "QF", "OF", "DOF", "TOF", "QOF"]


def table_value(table, cls, idx):
    """idx may be fractional: x.5 is the average of the two neighbouring steps."""
    def one(i):
        row = table[cls]
        return row[i] if i < len(row) else row[-1] - 0.8 * (i - len(row) + 1)
    lo = int(idx)
    return max(0.0, one(lo) if idx == lo else (one(lo) + one(lo + 1)) / 2)


def category_steps(row, category):
    if (offset := concurrent_offset(category)) is not None:
        return offset
    c = long_category(category or "Open").lower()
    if c in ("national", "nationals", "main", "main cup") or "open" in c:
        return 0
    try:
        info = ast.literal_eval(re.sub(r"np\.\w+\(([^)]*)\)", r"\1", row.get("category_info") or "{}"))
    except Exception:
        info = {}
    highest = next((v.get("is_highest_non_open_cat") for k, v in info.items() if k.strip().lower() == c), None)
    if row.get("tournament_name") in ("WUDC", "EUDC", "Australs") and c in ("esl", "efl"):
        return 0.5 if c == "esl" else 1
    return 1 if highest else 2


def unescape_json(text):
    """Turn \\uXXXX escapes into characters without mangling accents or emoji."""
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def adjudicators_from_results(base, rounds):
    """For a closed /adjudicators list: read ids and names from the public elimination results pages."""
    host, slug = base.split("/api/")[0], base.rsplit("/", 1)[1]
    found = {}
    for r in rounds:
        if r["stage"] != "E":
            continue
        page = fetch(f"{host}/{slug}/results/round/{r['seq']}/", as_json=False)
        if not page:
            continue
        page = unescape_json(page)
        for cell in re.finditer(r'adjudicator-name", "text": "(.*?)", "popover": \{"title": "Debate Adjudicators", '
                                r'"content": \[(.*?)\]', page):
            names = [html.unescape(re.sub(r"<.*?>", "", n))
                     for n in re.findall(r'<span class=\\?"d-inline\\?">(.*?)</span>', cell.group(1))]
            found.update(zip(re.findall(r"/adjudicator/(\d+)/", cell.group(2)), names))
    return [{"url": f"{base}/adjudicators/{i}", "name": n} for i, n in found.items()]


def judging(row, base, keys, listed, full):
    core = {name_key(n): n.strip() for n in (row.get("adjcore") or "").split(",") if name_key(n)}
    adjs = listing(base + "/adjudicators")
    closed = adjs is None
    if closed:
        adjs = adjudicators_from_results(base, listing(base + "/rounds") or [])
    # The sheet's adjcore column counts even when the tab does not tick the box or list the person.
    shown = {name_key(a.get("name")) for a in adjs}
    adjs = [dict(a, adj_core=a.get("adj_core") or name_key(a.get("name")) in core) for a in adjs]
    adjs += [{"url": f"core:{k}", "name": n, "adj_core": True} for k, n in core.items() if k not in shown]
    hits = {a["url"]: (a, w) for a in adjs if (w := match(a, row, keys, listed, full))}
    if closed and not hits:
        return "adjudicators unavailable", []
    if not hits:
        return None, []
    cls = row["judging_class"]
    bonus = (0.4 if row.get("is_premier_regional_major") == "TRUE" else 0) - (0.8 if row["format"] != "BP" else 0)
    rounds = listing(base + "/rounds") or []
    cats = {c["url"]: c["name"] for c in listing(base + "/break-categories") or []}
    by_cat = {}
    for r in sorted([r for r in rounds if r["stage"] == "E"], key=lambda r: r["seq"]):
        by_cat.setdefault(r.get("break_category"), []).append(r)
    best = {u: {} for u in hits}
    for bc, rs in by_cat.items():
        cname = cats.get(bc, "Open")
        for k, r in enumerate(rs):
            back = len(rs) - 1 - k
            for d in listing(r["_links"]["pairing"]) or []:
                a = d.get("adjudicators") or {}
                for u in hits:
                    roles = ["chair", "judge"] if u == a.get("chair") else ["judge"] if u in (a.get("panellists") or []) else []
                    for role in roles:
                        p = table_value(CHAIR if role == "chair" else JUDGE, cls, back + category_steps(row, cname))
                        lab = f"{cname} {STAGES[back] if back < len(STAGES) else 'R' + str(back)} {role.title()}"
                        if role not in best[u] or p > best[u][role][0]:
                            best[u][role] = (p, lab)
    out = []
    for u, (a, who) in hits.items():
        if a.get("adj_core"):
            ach = [{"detail": "Adjcore", "points": round(max(0, JUDGE[cls][0] - 0.8 + bonus), 2), "adjcore": True}]
        else:
            ach = [{"detail": lab, "points": round(max(0, p + bonus), 2), "adjcore": False} for p, lab in best[u].values()]
        out.append((who, a["name"], ach))
    return None, out


# ---------------------------------------------------------------- scoring

def ghosts(items, cat):
    out = []
    for a in items:
        v, g = a["points"], 0
        while v > 0.001:
            out.append({"a": a, "v": round(v, 2), "ghost": g, "cat": cat})
            v -= 0.8
            g += 1
    return out


def top(pool, n, adj_cap=None, per_cat=None):
    sel, adj, count = [], 0, {}
    for x in sorted(pool, key=lambda x: -x["v"]):
        if len(sel) == n:
            break
        if per_cat and count.get(x["cat"], 0) >= per_cat:
            continue
        if x["a"].get("adjcore") and x["cat"] == "J" and adj_cap is not None:
            if adj >= adj_cap:
                continue
            adj += 1
        sel.append(x)
        count[x["cat"]] = count.get(x["cat"], 0) + 1
    return sel


def mean_of(sel, n):
    return round(sum(x["v"] for x in sel) / n, 2)


def scores(speak, judge):
    sg, jg = ghosts(speak, "S"), ghosts(judge, "J")
    cross = [dict(x, v=round(x["v"] - 2.4, 2), cat="S") for x in jg if x["v"] > 2.4]
    cross += [dict(x, v=round(x["v"] - 4.8, 2), cat="J", a=dict(x["a"], adjcore=False)) for x in sg if x["v"] > 4.8]
    return {"S": mean_of(top(sg, 10), 10), "J": mean_of(top(jg, 10, adj_cap=5), 10),
            "C": mean_of(top(sg + jg + cross, 15, adj_cap=5, per_cat=10), 15)}


def label(x):
    a = x["a"]
    kind = a.get("type", "")
    return f'{a["tournament"]}: {(kind + " " + a["detail"]).strip()} ({x["v"]}{", ghost" if x["ghost"] else ""})'


def main():
    global CACHE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("applicants")
    ap.add_argument("--out", default="results")
    ap.add_argument("--sheet", help="CSV export of the List tab (downloaded if omitted)")
    ap.add_argument("--cache", help="API response cache (default: <out>/cache)")
    ap.add_argument("--threads", type=int, default=24)
    ap.add_argument("--full", action="store_true",
                    help="search every tab on the sheet, not just listed ones (much slower)")
    args = ap.parse_args()
    CACHE = args.cache or os.path.join(args.out, "cache")
    os.makedirs(CACHE, exist_ok=True)
    keys, listed = load_applicants(args.applicants)
    rows = load_sheet(args.sheet)
    if not args.full:
        rows = [r for r in rows if any(on_listed_tab(r, tabs) for tabs in listed.values())]
        none = [n for n, tabs in listed.items() if not any(on_listed_tab(r, tabs) for r in rows)]
        if none:
            print(f"WARNING: no listed tab found on the sheet for {', '.join(none)}. "
                  "Their score will be zero: fill in 'tabs' or use --full.")

    def one(row):
        base = api_base(row["home_url"])
        found, errors = [], []
        if not base:
            return row, found, ["no API address in the tab link"]
        for side, fn, col in (("S", speaking, "speaking_class"), ("J", judging, "judging_class")):
            if not row.get(col):
                continue
            try:
                err, hits = fn(row, base, keys, listed, args.full)
            except Exception as e:
                err, hits = f"{type(e).__name__}: {e}", []
            if err:
                errors.append(err)
            found += [(side, who, seen, ach) for who, seen, ach in hits]
        return row, found, errors

    ach = {n: {"S": [], "J": []} for n in listed}
    seen = {n: {"S": set(), "J": set(), "names": set()} for n in listed}
    problems = []
    with cf.ThreadPoolExecutor(args.threads) as ex:
        for row, found, errors in ex.map(one, rows):
            problems += [(row["tournament"], e) for e in errors]
            for side, who, tab_name, items in found:
                for a in items:
                    a.update(tournament=row["tournament"], year=row.get("year"))
                ach[who][side] += items
                seen[who][side].add(row["tournament"])
                seen[who]["names"].add(tab_name)

    results = []
    for name in listed:
        s, j = ach[name]["S"], ach[name]["J"]
        unmatched = [t for t in listed[name]
                     if not any(on_listed_tab(r, [t]) and r["tournament"] in seen[name]["S"] | seen[name]["J"] for r in rows)]
        results.append({
            "name": name, **scores(s, j),
            "speaking_tabs": len(seen[name]["S"]), "judging_tabs": len(seen[name]["J"]),
            "names_matched": sorted(seen[name]["names"]), "listed_but_not_found": unmatched,
            "speaking_achievements": s, "judging_achievements": j,
            "top_speaking": [label(x) for x in top(ghosts(s, "S"), 10)],
            "top_judging": [label(x) for x in top(ghosts(j, "J"), 10, adj_cap=5)]})
    results.sort(key=lambda r: -r["C"])

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "scores.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1, ensure_ascii=False)
    cols = ["name", "C", "S", "J", "speaking_tabs", "judging_tabs", "names_matched", "listed_but_not_found"]
    with open(os.path.join(args.out, "scores.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in results:
            w.writerow(["; ".join(r[c]) if isinstance(r[c], list) else r[c] for c in cols])
    with open(os.path.join(args.out, "unreadable_tabs.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["tournament", "problem"])
        w.writerows(problems)
    for r in results:
        print(f'{r["name"]:30} C {r["C"]:5}  S {r["S"]:5}  J {r["J"]:5}  tabs S{r["speaking_tabs"]:3} J{r["judging_tabs"]:3}')
    scope = "full scan" if args.full else "listed tabs only"
    print(f"{len(rows)} tabs checked ({scope}), {len(problems)} problems (see unreadable_tabs.csv)")


if __name__ == "__main__":
    main()
