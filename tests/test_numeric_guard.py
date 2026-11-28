"""Unit tests for the numeric guard (E4 asks for these explicitly)."""
import unittest

from assist import numbers as N


class Extraction(unittest.TestCase):
    def test_indian_grouping(self):
        self.assertEqual(N.values("Rs 12,40,000 per year"), {1240000.0})

    def test_western_grouping_same_value(self):
        self.assertEqual(N.values("Rs 1,240,000"), {1240000.0})

    def test_lakh_and_crore(self):
        self.assertEqual(N.values("about 12.4 lakh"), {1240000.0})
        self.assertEqual(N.values("Rs 1,200 crore"), {12000000000.0})
        self.assertEqual(N.values("5 lakh"), {500000.0})

    def test_session_is_a_string_not_two_numbers(self):
        self.assertEqual(N.values("session 2026-27"), {"2026-27"})
        self.assertEqual(N.values("session 2026-2027"), {"2026-27"})

    def test_citation_ids_are_ignored(self):
        self.assertEqual(N.values("Rs 50,000. [FEE-GVIMS-2026-27]"), {50000.0})

    def test_phone_style_groups(self):
        self.assertEqual(N.values("call 1800-000-0000"), {"1800-000-0000"})


class Guard(unittest.TestCase):
    src = "Haryana. | Service bond amount | Rs 10,00,000 | Compulsory service | 2 years |"
    other_state = "Bihar. | Service bond amount | Rs 5,00,000 |"

    def test_supported_number_passes(self):
        self.assertEqual(N.check_sentence("The Haryana bond is Rs 10,00,000.", [self.src]), [])

    def test_equivalent_form_passes(self):
        self.assertEqual(N.check_sentence("The Haryana bond is Rs 10 lakh.", [self.src]), [])

    def test_incident_one_is_blocked(self):
        # The number exists in the retrieved set (Bihar) but NOT in the cited doc.
        bad = N.check_sentence("The Haryana bond is Rs 5 lakh.", [self.src])
        self.assertEqual(bad, ["5 lakh"])

    def test_number_from_uncited_chunk_is_blocked(self):
        g = N.guard([("The bond is Rs 5,00,000.", ["HR#r2"])],
                    {"HR#r2": self.src, "BR#r2": self.other_state})
        self.assertFalse(g.passed)
        self.assertEqual(g.kept, [])

    def test_no_rounding(self):
        self.assertEqual(N.check_sentence("Tuition is about Rs 12 lakh.", ["Rs 12,40,000"]), ["12 lakh"])

    def test_sentence_with_number_and_no_citation_fails(self):
        g = N.guard([("Tuition is Rs 12,40,000.", [])], {})
        self.assertFalse(g.passed)

    def test_bad_sentence_dropped_good_sentence_kept(self):
        chunks = {"A": "Rs 10,00,000", "B": "2 years"}
        g = N.guard([("Bond is Rs 10,00,000.", ["A"]), ("Service is 3 years.", ["B"])], chunks)
        self.assertFalse(g.passed)
        self.assertEqual([s for s, _ in g.kept], ["Bond is Rs 10,00,000."])
        self.assertEqual(g.violations[0].number, "3")

    def test_sentence_without_numbers_passes(self):
        self.assertTrue(N.guard([("Carry your admit card.", ["X"])], {"X": "admit card"}).passed)

    def test_wrong_session_is_blocked(self):
        self.assertEqual(N.check_sentence("For session 2025-26 it is Rs 10,00,000.", [self.src + " 2026-27"]),
                         ["2025-26"])


if __name__ == "__main__":
    unittest.main()
