"""Speaking side of Andrew Chen's Auto Debating CV method (v1.8, BP version defaults).
Source: "Auto Debating CVs: How It Works", https://docs.google.com/document/d/1d-ZcQPN1g3_g94LtyjTSj5jMjukHiQktCRu5U-lKqWc

Tournament strength comes from the List of Tournaments sheet (`speaking_class`, and per-category
classes in `category_info`): recomputing X needs the WUDC-breaker list, which the API doesn't give.
Individual performance = up to 3 achievements per tournament (outround reached, team tab position,
speaker tab position), each scored from the class table, with pro-am and premier-major adjustments.
"""
import ast, re, statistics as st

CLASSES = ["S-WUDC", "S-AAA+", "S-AAA", "S-AA+", "S-AA", "S-A+", "S-A", "S-B", "S-C", "S-D", "S-E"]
WIN_POINTS = dict(zip(CLASSES, [10.2, 9.8, 9.4, 9.0, 8.6, 8.2, 7.8, 7.0, 6.2, 5.4, 4.6]))
STAGES = ["Win", "GF", "SF", "QF", "OF", "DOF", "QOF"]
STEP = 0.8
PRM_BONUS = 0.4            # WUDC, NAUDC, CMUDE, EUDC, PAUDC, ABP, Australs, WSDC, UADC
GHOST_DEDUCTION = 0.8
TOP_N = 10

# cumulative places that count as reaching each stage: (team tab, speaker tab)
TAB_CUTS = {
    "BP":       ([1, 4, 8, 16, 32, 64, 128], [2, 8, 16, 32, 64, 128, 256]),
    "3v3":      ([1, 2, 4, 8, 16, 32, 64],   [3, 6, 12, 24, 48, 96, 192]),   # AP, Australs, World Schools
    "NorthAms": ([1, 2, 4, 8, 16, 32, 64],   [2, 4, 8, 16, 32, 64, 128]),
}
# (semi threshold, full threshold) for pro-am status, by format
PROAM = {"BP": (0.75, 1.01), "AP": (0.41, 0.55), "Australs": (0.30, 0.41), "WS": (0.50, 0.67), "NorthAms": (0.75, 1.01)}
PROAM_ADJ = {  # (team achievements, speaker-tab achievement)
    "am": (-1.6, -0.8), "semi-am": (-0.8, -0.4), "pro": (0.4, 0.0), "semi-pro": (0.2, 0.0), "": (0.0, 0.0)}


def fmt_family(fmt):
    f = (fmt or "BP").lower()
    if f in ("ap", "australs") or "world schools" in f or f == "ws": return "3v3"
    if "northam" in f: return "NorthAms"
    return "BP"


def points(cls, stage):
    """Points for reaching `stage` (index into STAGES or name) at a tournament of class `cls`."""
    i = STAGES.index(stage) if isinstance(stage, str) else stage
    if cls not in WIN_POINTS or i is None or i >= len(STAGES): return None
    return round(max(0.0, WIN_POINTS[cls] - STEP * i), 2)


def tab_stage(place, fmt, kind):
    """Stage index equivalent to finishing `place` on the team ('team') or speaker ('speaker') tab."""
    cuts = TAB_CUTS[fmt_family(fmt)][0 if kind == "team" else 1]
    return next((i for i, c in enumerate(cuts) if place <= c), None)


def outround_stage(elim_names_in_category, reached_name, won_final):
    """Stage reached, counting rounds back from the category's final, so partial or oddly named rounds
    (pre-quarters, partial double-octos) land on the right step. Final -> GF (Win if won)."""
    if reached_name is None: return None
    back = len(elim_names_in_category) - 1 - elim_names_in_category.index(reached_name)
    return 0 if (back == 0 and won_final) else back + 1


def category_class(sheet_row, category):
    """Speaking class of a non-open category from the sheet's category_info, or None."""
    raw = sheet_row.get("category_info") or "{}"
    try:
        info = ast.literal_eval(re.sub(r"np\.\w+\(([^)]*)\)", r"\1", raw))
    except Exception:
        return None
    for k, v in info.items():
        if k.strip().lower() == (category or "").strip().lower():
            return v.get("speaking_class")
    return None


def proam_status(my_avg, teammate_avgs, fmt):
    """'am', 'semi-am', 'pro', 'semi-pro' or ''. Teammates with < half the prelim speeches are ignored."""
    if my_avg is None or not teammate_avgs: return ""
    fam = {"AP": "AP", "Australs": "Australs"}.get(fmt, "BP")
    semi, full = PROAM[fam]
    gap_down = round(max(teammate_avgs) - my_avg, 2)
    gap_up = round(my_avg - max(teammate_avgs), 2)
    if gap_down >= full: return "am"
    if gap_down >= semi: return "semi-am"
    if gap_up >= full: return "pro"
    if gap_up >= semi: return "semi-pro"
    return ""


def achievements(*, cls, fmt, is_prm, team_rank, team_pool, speaker_rank, speaker_pool,
                 outround_category=None, outround_class=None, outround_stage_idx=None, proam=""):
    """Up to three scored achievements for one speaker at one tournament.
    team_pool / speaker_pool = teams / speakers with >= half the prelims (for the top-half eligibility rule)."""
    out, t_adj, s_adj = [], *PROAM_ADJ[proam]
    bonus = PRM_BONUS if is_prm else 0.0
    if outround_stage_idx is not None:
        oc = cls if not outround_category or outround_category.lower() == "open" else outround_class
        idx = outround_stage_idx
        if outround_category and outround_category.lower() != "open" and cls == "S-E":
            idx += 1  # S-E tournaments: non-open outrounds drop one step
        p = points(oc, idx)
        if p is not None:
            out.append({"type": "Outround", "detail": f"{outround_category or 'Open'} {STAGES[idx] if idx < len(STAGES) else '-'}",
                        "class": oc, "points": round(max(0.0, p + bonus + t_adj), 2)})
    if team_rank and team_pool and team_rank <= team_pool / 2:
        i = tab_stage(team_rank, fmt, "team")
        if i is not None:
            out.append({"type": "Team tab", "detail": f"{team_rank} of {team_pool} = {STAGES[i]}",
                        "class": cls, "points": round(max(0.0, points(cls, i) + bonus + t_adj), 2)})
    if speaker_rank and speaker_pool and speaker_rank <= speaker_pool / 2:
        i = tab_stage(speaker_rank, fmt, "speaker")
        if i is not None:
            out.append({"type": "Speaker tab", "detail": f"{speaker_rank} of {speaker_pool} = {STAGES[i]}",
                        "class": cls, "points": round(max(0.0, points(cls, i) + bonus + s_adj), 2)})
    return out


def cv_score(achievement_points, n=TOP_N, ghost=GHOST_DEDUCTION):
    """Speaking CV score: mean of the top n achievements, where every achievement also yields ghost
    copies at -0.8, -1.6, ... (savings provision). Never decreases with more tournaments."""
    pool = []
    for p in achievement_points:
        v = p
        while v > 0:
            pool.append(round(v, 2)); v -= ghost
    pool.sort(reverse=True)
    top = pool[:n] + [0.0] * max(0, n - len(pool))
    return round(st.mean(top), 2)
