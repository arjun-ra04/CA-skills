"""Offline tests with invented people. Run: python3 -m unittest discover -s tests"""
import os, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for d in ("ia-budget", "adj-feedback", "auto-cv-ia-scoring"):
    sys.path.insert(0, os.path.join(ROOT, d, "scripts"))
import allocate, feedback, score


def ia(name, lo, hi, rounds=9, rating=7, cv=6, status=""):
    return {"name": name, "min": lo, "opt": hi, "rounds_available": rounds, "ca_rating": rating,
            "cv_score": cv, "status": status}


class Budget(unittest.TestCase):
    def run_it(self, people, budget, **kw):
        allocate.priority(people, 9, 0.7, 10, 10)
        return allocate.allocate(people, budget, **kw)

    def test_never_overspends_or_funds_below_minimum(self):
        people = [ia(f"P{i}", 100 + 37 * i, 200 + 41 * i, rating=3 + i % 7) for i in range(12)]
        for mode in ("ranked", "value"):
            for budget in (0, 99, 500, 1777, 10**6):
                offers, left = self.run_it(people, budget, mode=mode)
                self.assertLessEqual(sum(offers.values()) + left, budget)
                for p in people:
                    if p["name"] in offers:
                        self.assertTrue(p["min"] <= offers[p["name"]] <= p["opt"])

    def test_modes_differ_when_one_expensive_judge_competes_with_two(self):
        people = [ia("Star", 1000, 1000, rating=10, cv=9), ia("A", 500, 500, rating=8), ia("B", 500, 500, rating=8)]
        self.assertEqual(set(self.run_it(people, 1000)[0]), {"Star"})
        self.assertEqual(set(self.run_it(people, 1000, mode="value")[0]), {"A", "B"})

    def test_must_exclude_reserve_and_zero_rounds(self):
        people = [ia("Must", 300, 300, rating=1, status="must"), ia("No", 0, 0, status="exclude"),
                  ia("Away", 0, 0, rounds=0), ia("Ok", 100, 900)]
        offers, left = self.run_it(people, 1000, reserve=0.1)
        self.assertEqual(offers, {"Must": 300, "Ok": 600})
        self.assertEqual(left, 0)


class BudgetAsks(unittest.TestCase):
    def load(self, rows, **kw):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
            f.write("name,min_funding,optimal_funding,rounds_available,ca_rating,cv_score,currency,basis\n" + rows)
        self.addCleanup(os.remove, f.name)
        return allocate.load(f.name, **kw)

    def test_converts_currency_and_per_round_asks(self):
        rates = allocate.parse_rates(["EUR=1.1"], "usd")
        a, b, c = self.load("A,100,200,9,7,6,EUR,\nB,20,30,9,7,6,eur,per round\nC,50,50,9,7,6,,total\n",
                            rates=rates, currency="USD", per_round_count=5)
        self.assertEqual((a["min"], a["opt"]), (110, 220))  # not 111 from float noise
        self.assertEqual((b["min"], b["opt"]), (110, 165))
        self.assertEqual((c["min"], c["currency"], c["rate"]), (50, "USD", 1.0))

    def test_never_guesses_a_rate_or_round_count(self):
        for rows, kw in (("A,1,1,9,7,6,GBP,\n", {"currency": "USD", "rates": {"USD": 1.0}}),
                         ("A,1,1,9,7,6,EUR,\n", {}),
                         ("A,1,1,9,7,6,,per_round\n", {})):
            with self.assertRaises(SystemExit):
                self.load(rows, **kw)


class Feedback(unittest.TestCase):
    def raw(self):
        u = "https://tab.example/api/v1/tournaments/t"
        adj = lambda i, n: {"url": f"{u}/adjudicators/{i}", "name": n}
        team = lambda i, n: {"url": f"{u}/teams/{i}", "short_name": n, "speakers": []}
        debate = {"url": f"{u}/rounds/1/pairings/10", "round_seq": 1, "round_name": "R1", "stage": "P",
                  "adjudicators": {"chair": f"{u}/adjudicators/1", "panellists": [f"{u}/adjudicators/2"]},
                  "ballots": [{"version": 1, "confirmed": True, "result": {"sheets": [{"teams": [
                      {"team": f"{u}/teams/{i}", "points": 4 - i} for i in (1, 2, 3, 4)]}]}}]}

        def fb(source, score_, version=1, **kw):
            return dict({"adjudicator": f"{u}/adjudicators/1", "source": f"{u}/{source}", "debate": debate["url"],
                         "score": score_, "version": version, "confirmed": True, "answers": []}, **kw)
        angry = fb("teams/4", 2, answers=[{"question": f"{u}/feedback-questions/1",
                                           "answer": "Imogen ignored us and so did Quill."}])
        return {"feedback": [fb("teams/1", 3, version=1), fb("teams/1", 8, version=2), fb("teams/2", 8),
                             fb("adjudicators/2", 7), angry],
                "questions": [{"url": f"{u}/feedback-questions/1", "name": "Comment"}],
                "adjudicators": [adj(1, "Imogen Vale"), adj(2, "Quill Marsh")],
                "teams": [team(i, f"Team {c}") for i, c in enumerate("ABCD", 1)], "rounds": [], "debates": [debate]}

    def test_latest_version_outlier_and_placing(self):
        rows, summary, _ = feedback.analyse(self.raw())
        self.assertEqual(len(rows), 4)
        low = next(r for r in rows if r["source_id"] == "T4")
        self.assertIn("outlier-low", low["flags"])
        self.assertIn("low-placed-source", low["flags"])
        self.assertEqual(low["source_placing"], "4th")
        self.assertEqual(next(r for r in rows if r["source_id"] == "T1")["score"], 8.0)
        self.assertEqual(summary[0]["n"], 4)

    def test_names_are_coded_inside_comments(self):
        code, _ = feedback.pseudonymiser(self.raw())
        self.assertEqual(code("Imogen ignored us and so did Quill Marsh."), "ADJ001 ignored us and so did ADJ002.")

    def test_token_is_not_sent_over_http(self):
        with self.assertRaises(SystemExit):
            feedback.api_base("http://tab.example/t")


class Scoring(unittest.TestCase):
    def test_names(self):
        self.assertEqual(score.clean("Zoë 'The Hammer' Quill 2"), "zoe quill")
        self.assertEqual(score.name_key("Mary Jane Doe"), score.name_key("Maryjane Doe"))
        self.assertEqual(score.clean("Sean O'Brien"), "sean obrien")

    def test_listed_tabs_are_the_default_scope(self):
        row = {"tournament": "Invented Open", "home_url": "https://tab.example/inv/"}
        keys, person = {"imogenvale": "Imogen Vale"}, {"name": "Imogen Vale"}
        for tabs, default, full in (([], None, "Imogen Vale"), (["https://tab.example/inv/tab/"], "Imogen Vale", "Imogen Vale")):
            self.assertEqual(score.match(person, row, keys, {"Imogen Vale": tabs}), default)
            self.assertEqual(score.match(person, row, keys, {"Imogen Vale": tabs}, full=True), full)

    def test_voting_panel_needs_a_majority(self):
        sheet = lambda won: {"teams": [{"team": "x", "win": won}]}
        ballot = lambda votes: {"result": {"sheets": [sheet(v) for v in votes]}}
        self.assertFalse(score.won_final(ballot([True, False, False]), "x"))
        self.assertTrue(score.won_final(ballot([True, True, False]), "x"))

    def test_escapes(self):
        self.assertEqual(score.unescape_json("Ren\\u00e9 \\ud83d\\ude00 é"), "René \U0001F600 é")


if __name__ == "__main__":
    unittest.main()
