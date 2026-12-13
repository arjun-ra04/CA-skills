---
name: auto-cv-ia-scoring
description: Score debate IA / adjudicator applicants from public Tabbycat tabs using Andrew Chen's Auto Debating CV method (speaking, judging and combined CV scores). Use when a CA team asks to pull, score, compare or check applicants' CVs, or to contextualise achievements across circuits.
---

# Auto CV scoring for IA applicants

Scores **contextualise** CVs across circuits. They measure CVs, not judging ability, and never replace the CA team's own ratings. Say this whenever you present them.

Method and tournament classes are Andrew Chen's ("Auto Debating CVs: How It Works", https://docs.google.com/document/d/1d-ZcQPN1g3_g94LtyjTSj5jMjukHiQktCRu5U-lKqWc) and the "List of Tournaments (Main)" sheet. This skill is an independent implementation of the BP version.

## Steps

1. **Build `applicants.csv`** (`name, variants, tabs`) from the application responses (usually a Google Form feeding a Google Sheet; read it through a connector or a CSV download). `tabs` holds the tournaments the applicant listed. Add spellings you can see in their form (full legal name, initials, family-name-first).
2. **Run** from a working folder outside this skill: `python3 <skill>/scripts/score.py applicants.csv --out results`. By default this reads **only the tabs each applicant listed**, so `tabs` must be filled in and the score covers only those.
   - Add `--full` to search every tab on the list, which finds results they left off. It takes several minutes or more on the first run, so use it only when the CA team asks, and tell them first. Say which mode a score came from and never compare scores across the two modes.
3. **Check identity before reporting.** For each applicant look at `names_matched` and `listed_but_not_found`:
   - Zero or very few tabs for someone with a long CV means a spelling or a listed tab is missing. Add them and rerun.
   - A common name may pick up a namesake. Compare the tournaments with what they listed, and ask the CA team when unsure.
   - A one-word name is matched only on tabs they listed, even with `--full`.
4. **Check `listed_but_not_found`** by hand. Usual reasons: the tab is not on the list, is closed or deleted, or the name is redacted. These achievements are **not** in the score. Never treat a claim as false because the script did not find it.
5. **Report** C, S and J with the top achievements behind them, the number of tabs found, and the unreadable tabs.

## Scores

- **S**: mean of the top 10 speaking achievements. **J**: top 10 judging, at most 5 from adjcore. **C**: top 15, at most 10 from either side.
- Each achievement also counts as ghost copies at 0.8 less each, so attending more tournaments never lowers a score.

## Limits

Public API and public results pages only; no category is scored for closed or non-Tabbycat tabs. Only tabs on the sheet are read, so recent tournaments may be missing. BP-version defaults are applied to other formats. This implementation may differ from Andrew's own in edge cases.

## Care

Applications and scores are personal data. Keep them in the CA team's own storage, do not commit them to a repository, and share an applicant's score only with the CA team (or that applicant).
