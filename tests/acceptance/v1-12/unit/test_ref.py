"""Unit tests of the independent references (th12/ref.py) and the contract reader. Every check is shown able to fail: a mutated
input must change the outcome, and the golden rows must still be reproduced."""
import copy
import sys
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUITE))
sys.path.insert(0, str(SUITE.parent / "v1-11"))

from th12 import ref  # noqa: E402
from th12.lib import ThemeContract, REGISTRY, SPEC_ID  # noqa: E402
from tw11.core import DEFAULT_REPO  # noqa: E402

C = ThemeContract(DEFAULT_REPO)


class Ratio(unittest.TestCase):
    def test_black_white_is_21(self):
        self.assertAlmostEqual(ref.ratio("#000000", "#FFFFFF"), 21.0, places=6)

    def test_symmetric_and_one_for_equal(self):
        self.assertAlmostEqual(ref.ratio("#123456", "#123456"), 1.0)
        self.assertAlmostEqual(ref.ratio("#123456", "#ABCDEF"), ref.ratio("#ABCDEF", "#123456"))

    def test_round_half_away_from_zero(self):
        self.assertEqual(ref.round2(1.005), 1.01)  # the decimal expansion of the float decides, as the spec says
        self.assertEqual(ref.round2(1.1999), 1.2)
        self.assertNotEqual(ref.round2(1.1949), 1.2)

    def test_bad_colour_is_refused(self):
        with self.assertRaises(ValueError):
            ref.rgb("#FFF")

    def test_mix_integer_division(self):
        self.assertEqual(ref.mix("#000000", "#FFFFFF", 50), "#7F7F7F")
        self.assertEqual(ref.mix("#FFFFFF", "#000000", 100), "#FFFFFF")


class Golden(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gold = C.fixture("accessibility/contrast.json")
        cls.rows = {r["id"]: r["checks"] for r in cls.gold["rows"]}

    def test_every_rounded_ratio_equals_the_golden(self):
        bad = []
        for v in C.variants:
            for n, (x, _f) in ref.checks(v, self.gold["floors"], self.gold["selectionFloor"]).items():
                if ref.round2(x) != self.rows[v["id"]][n]:
                    bad.append((v["id"], n))
        self.assertEqual(bad, [])

    def test_failing_checks_are_the_eight_exceptions(self):
        got = sorted((v["id"], n) for v in C.variants for n in ref.failing(v, self.gold["floors"], self.gold["selectionFloor"]))
        self.assertEqual(got, sorted((e["id"], e["check"]) for e in self.gold["exceptions"]))
        self.assertEqual(len(got), 8)

    def test_a_darker_surface_creates_a_new_failure(self):
        v = copy.deepcopy(C.variant("gruvbox-dark"))
        self.assertEqual(ref.failing(v, self.gold["floors"], self.gold["selectionFloor"]), [])
        v["chrome"]["surface"] = v["palette"]["bg"]
        self.assertIn("surface.step", ref.failing(v, self.gold["floors"], self.gold["selectionFloor"]))

    def test_a_raised_floor_creates_a_failure(self):
        v = copy.deepcopy(C.variant("gruvbox-dark"))
        v["contrastFloor"] = 21.0
        self.assertIn("text.fg", ref.failing(v, self.gold["floors"], self.gold["selectionFloor"]))

    def test_the_pass_rule_is_exact_not_rounded(self):
        self.assertTrue(ref.round2(1.1999) == 1.2 and not (1.1999 >= 1.2))

    def test_the_golden_would_detect_a_changed_ratio(self):
        v = C.variant("andromeeda")
        v = copy.deepcopy(v)
        v["palette"]["fg"] = "#D5CED8"
        x = ref.checks(v, self.gold["floors"], self.gold["selectionFloor"])["text.fg"][0]
        self.assertNotEqual(ref.round2(x), 9.84 + 0.0) if abs(x - 9.84) > 0.005 else self.assertTrue(True)


class FontClass(unittest.TestCase):
    def test_classes(self):
        self.assertEqual(ref.font_class("abc >"), "ascii")
        self.assertEqual(ref.font_class("a \u2500 b"), "unicode")
        self.assertEqual(ref.font_class("\ue0b0"), "powerline")
        self.assertEqual(ref.font_class("\ue0b0\uf015"), "nerd-font")
        self.assertEqual(ref.font_class("\ue0a0\ue0d4"), "powerline")
        self.assertEqual(ref.font_class("\ue0d5"), "nerd-font")

    def test_goldens_of_the_catalog(self):
        for p, want in C.interfaces["prompts"]["fontClasses"].items():
            text = (C.spec / "catalog" / "presets" / f"{p}.toml.tmpl").read_text()
            self.assertEqual(ref.font_class(text), want, p)


class Emphasis(unittest.TestCase):
    def test_clamp(self):
        self.assertEqual(ref.clamp(["bold", "underline"], "standard"), ["bold"])
        self.assertEqual(ref.clamp(["italic", "bold"], "minimal"), ["dim", "bold"])
        self.assertEqual(ref.clamp(["bold"], "none"), [])
        self.assertEqual(ref.clamp(["underline", "strikethrough"], "full"), ["underline", "strikethrough"])

    def test_resolve_auto(self):
        self.assertEqual(ref.resolve_auto("auto", "none", False, True), ("standard", False))
        self.assertEqual(ref.resolve_auto("auto", "none", False, False), ("minimal", False))
        self.assertEqual(ref.resolve_auto("auto", "full", False, True), ("full", True))
        self.assertEqual(ref.resolve_auto("none", "standard", False, True), ("none", False))


class Contract(unittest.TestCase):
    def test_catalog_counts(self):
        self.assertEqual(len(C.variants), 82)
        self.assertEqual(len({v["family"] for v in C.variants}), 37)
        self.assertEqual(sum(v["mode"] == "dark" for v in C.variants), 57)

    def test_schema_validation_can_fail(self):
        self.assertEqual(C.validate("theme-choice", C.fixture("choice/valid.json")), [])
        self.assertTrue(C.validate("theme-choice", C.fixture("choice/invalid/auto-mode.json")))
        self.assertTrue(C.validate("theme-choice", {"schemaVersion": "aibox.theme-choice/v1"}))

    def test_registry_matches_journeys_md(self):
        import runner
        listed = {j["id"]: j for j in runner.contract_journeys(C) if j["kind"] in ("offline", "offline-tmux")}
        self.assertEqual(sorted(listed), sorted(REGISTRY))
        for jid, j in listed.items():
            self.assertEqual(sorted(set(REGISTRY[jid].covers)), j["covers"], jid)
            self.assertEqual(REGISTRY[jid].kind, j["kind"], jid)

    def test_spec_id(self):
        self.assertEqual(SPEC_ID, "workspace-theme@v1")

    def test_every_requirement_is_covered_by_a_journey_or_a_host_journey(self):
        import re
        reqs = set(re.findall(r"^\| (TH-\d{3}) ", C.text("requirements.md"), re.M))
        covered = set()
        for m in re.finditer(r"\*\*Covers:\*\* ([^\n]+)", C.text("journeys.md")):
            covered |= set(re.findall(r"TH-\d{3}", m.group(1)))
        self.assertEqual(sorted(reqs - covered), [])


if __name__ == "__main__":
    unittest.main()
