---
name: ia-budget
description: Recommend funding offers for independent adjudicators from their minimum and optimal asks, round availability, the CA team's ratings, Auto CV scores and the convener's budget. Use when a CA team or convener asks who to fund, how much to offer, or how to split an IA budget.
---

# IA budget allocation

The output is a **recommendation** for the CA team and convener. Never send an offer or write to the funding sheet without being asked.

## Inputs

1. The IA sheet, usually the Google Form responses: each applicant's minimum required and optimal funding, and rounds available. Funding is normally a total for the tournament, not a per-round rate. Read it through a Google Sheets connector or a CSV download; do not ask anyone to make it public.
2. The CA team's rating of each judge. If it is missing for anyone, ask; do not substitute the CV score.
3. Auto CV score (from `auto-cv-ia-scoring`; default to C).
4. The IA budget set by the convener, and the number of rounds.

Build `ias.csv`: `name, min_funding, optimal_funding, rounds_available, ca_rating, cv_score, status`.

**Clean the asks first, and list every change for the CA team:** convert to one currency and state the rate and date; if someone has given a per-round figure, confirm the total with the CA team; treat registration-only asks as 0 if registration is budgeted separately; resolve ranges and prose ("flights from X") by asking, not guessing.

## Ask before running

- CA rating against CV score weight (default 0.7 / 0.3).
- Reserve to hold back for declines and visa drop-outs (default none).
- Must-fund and excluded people (`status` = `must` / `exclude`), including conflicts and diversity or regional priorities. The script does not infer these.
- Whether there is a minimum number of rounds.

## Run

`python3 <skill>/scripts/allocate.py ias.csv --budget N --rounds R --out offers.csv`

- Priority = (weighted rating and CV score) × share of rounds available.
- `ranked` (default): fund down the priority list at each minimum ask, skipping asks that no longer fit, then top up toward optimal in the same order.
- `value`: the set with the most total priority for the money. It favours more, cheaper judges. The script prints how the two differ; show that trade-off.

## Present

Offers, total, unspent and reserve; the waitlist in order; every `REVIEW` row (someone strong who is priced out, where a partial offer may be worth proposing); and what an extra 10% of budget would change (rerun with the larger number).

Asks and ratings are confidential. Keep them out of repositories and public links.
