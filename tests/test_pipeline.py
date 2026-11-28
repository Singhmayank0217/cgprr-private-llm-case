"""Retrieval, answering, matcher and capacity-model tests."""
import unittest

from assist.answer import answer, naive_answer
from assist.index import Filters, Index
from assist import numbers as N
from capacity.model import MODELS, Inputs, concurrency, worst_hour
from hirrx.match import CandidateStore, fairness, gap_invariance, load, rank, score

IX = Index()


class Retrieval(unittest.TestCase):
    def test_session_filter_is_hard(self):
        hits = IX.search("GVIMS tuition fee", Filters(session="2026-27"), k=50)
        self.assertTrue(all(h.chunk.doc.session in (None, "2026-27") for h in hits))

    def test_superseded_never_retrieved(self):
        hits = IX.search("DPIMS hostel fee", Filters(session="2026-27"), k=50)
        self.assertNotIn("FEE-DPIMS-2026-27-v1", {h.chunk.doc.id for h in hits})

    def test_unofficial_never_retrieved(self):
        hits = IX.search("guaranteed management seat broker", Filters(), k=50)
        self.assertTrue(all(h.chunk.doc.official for h in hits))

    def test_tables_chunked_by_row_with_header(self):
        rows = [c for c in IX.chunks if c.doc.id == "FEE-GVIMS-2026-27" and c.row_label]
        self.assertEqual(len(rows), 3)
        self.assertTrue(all("2026-27" in c.text and "GVIMS" in c.text for c in rows))


class Answering(unittest.TestCase):
    def test_roman_bengali_fee(self):
        a = answer("SMC-te hostal-er phees koto lagbe?", IX)
        self.assertFalse(a.refused)
        self.assertIn(132000.0, N.values(a.text))
        self.assertEqual(a.cited_docs, ["FEE-SMC-2026-27"])

    def test_corrigendum_wins(self):
        a = answer("What is the hostel fee at DPIMS Pune for 2026-27?", IX)
        self.assertIn(205000.0, N.values(a.text))
        self.assertNotIn(240000.0, N.values(a.text))

    def test_previous_session_phrase(self):
        a = answer("Pichhle saal AHMC ki padhai ki fees kitni thi?", IX)
        self.assertEqual(a.query.session, "2025-26")
        self.assertIn(1420000.0, N.values(a.text))

    def test_refuses_unknown_institution(self):
        self.assertTrue(answer("What is the tuition fee at AIIMS Delhi?", IX).refused)

    def test_refuses_missing_session(self):
        self.assertTrue(answer("SMC tuition fee in 2027-28?", IX).refused)

    def test_incident_one_replay(self):
        q = "Haryana private college bond kitna hai?"
        pilot = naive_answer(q, IX)
        g = N.guard(pilot.sentences, {c.id: c.text for c in IX.chunks})
        self.assertFalse(g.passed, "the guard must block the pilot's Rs 5 lakh answer")
        ours = answer(q, IX)
        self.assertIn(1000000.0, N.values(ours.text))
        self.assertEqual(ours.cited_docs, ["BOND-HR-2026-27"])

    def test_every_answer_cites_and_passes_guard(self):
        from assist.evaluate import load_questions
        for q in load_questions():
            a = answer(q["q"], IX)
            if a.refused:
                continue
            self.assertTrue(a.cited_docs, q["id"])
            for sent, cites in a.sentences:
                texts = [IX.chunk_by_id[c].text for c in cites]
                self.assertEqual(N.check_sentence(sent, texts), [], q["id"])


class Hirrx(unittest.TestCase):
    resumes, jobs = load()

    def test_maternity_gap_does_not_change_score(self):
        g = gap_invariance(self.resumes, self.jobs, "R07")
        self.assertTrue(g["all_equal"])

    def test_explanations_never_mention_gaps(self):
        for job in self.jobs:
            for s in rank(self.resumes, job):
                text = " ".join(s.explanation).lower().replace("not used: career breaks", "")
                for word in ("maternity", "gap", "break", "leave"):
                    self.assertNotIn(word, text, (s.resume_id, job["id"]))

    def test_group_attribute_is_not_a_feature(self):
        r = dict(self.resumes[0]); flipped = dict(r, group="M" if r["group"] == "F" else "F")
        for job in self.jobs:
            self.assertEqual(score(r, job).score, score(flipped, job).score)

    def test_ineligible_scored_zero_and_ranked_last(self):
        ranked = rank(self.resumes, self.jobs[3])
        first_bad = next(i for i, s in enumerate(ranked) if not s.eligible)
        self.assertTrue(all(not s.eligible and s.score == 0 for s in ranked[first_bad:]))

    def test_fairness_report_shape(self):
        f = fairness(self.resumes, self.jobs, permutations=200)
        self.assertIn(f["verdict"], {"PASS", "REVIEW", "INSUFFICIENT DATA"})
        self.assertTrue(0 <= f["selection_rate_ratio"] <= 1)

    def test_erasure_removes_everything(self):
        st = CandidateStore.load(self.resumes, self.jobs)
        receipt = st.erase("R07", "DPDP-REQ-0001")
        self.assertTrue(receipt["verified_absent"])
        h = st.holdings("R07")
        self.assertIsNone(h["resume"])
        self.assertFalse(h["has_vector"] or h["cached_scores"] or h["cached_explanations"])
        self.assertNotIn("R07", str(st.erasure_log))


class Capacity(unittest.TestCase):
    def test_kv_bytes_per_token(self):
        self.assertEqual(MODELS["L"].kv_bytes_per_token(2), 262_144)     # 256 KiB
        self.assertEqual(MODELS["XL"].kv_bytes_per_token(2), 327_680)    # 320 KiB

    def test_concurrency_b1(self):
        inp = Inputs()
        self.assertEqual(concurrency(MODELS["L"], inp, 2)["sequences"], 26)
        self.assertEqual(concurrency(MODELS["L"], inp, 1)["sequences"], 52)
        self.assertEqual(concurrency(MODELS["XL"], inp, 2)["sequences"], 2)
        self.assertEqual(concurrency(MODELS["XL"], inp, 1)["sequences"], 4)

    def test_result_day_load(self):
        w = worst_hour(Inputs(), 60_000)
        self.assertAlmostEqual(w["requests_per_s"], 17.5)
        self.assertAlmostEqual(w["prompt_tok_s"], 56_000)
        self.assertAlmostEqual(w["output_tok_s"], 4_900)


if __name__ == "__main__":
    unittest.main()
