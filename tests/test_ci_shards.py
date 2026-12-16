"""The CI shard plan (.github/scripts/ci_shards.py) covers every test module once and matches ci.yml."""

import importlib.util
import re
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / ".github" / "scripts" / "ci_shards.py"
CI = REPO / ".github" / "workflows" / "ci.yml"

_spec = importlib.util.spec_from_file_location("ci_shards", str(SCRIPT))
ci_shards = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_shards)


class ShardPlan(unittest.TestCase):

    def test_every_module_in_exactly_one_shard(self):
        mods = ci_shards.modules()
        self.assertIn("test_ci_shards", mods)
        plan = ci_shards.plan(mods)
        placed = [m for ms in plan.values() for m in ms]
        self.assertEqual(sorted(placed), mods)
        self.assertEqual(len(placed), len(set(placed)))

    def test_core_has_no_ui_suites_and_ui_shards_only_ui(self):
        plan = ci_shards.plan(ci_shards.modules())
        self.assertFalse([m for m in plan["core"] if m.startswith("test_ui_")])
        for name, ms in plan.items():
            if name != "core":
                self.assertTrue(ms, name)
                self.assertTrue(all(m.startswith("test_ui_") for m in ms), name)

    def test_ui_shards_are_balanced(self):
        plan = ci_shards.plan(ci_shards.modules())
        loads = [sum(ci_shards.UI_SECONDS.get(m, ci_shards.DEFAULT_UI_SECONDS) for m in ms)
                 for name, ms in plan.items() if name != "core"]
        self.assertLess(max(loads) - min(loads), max(ci_shards.UI_SECONDS.values()))

    def test_timings_name_only_existing_suites(self):
        self.assertLessEqual(set(ci_shards.UI_SECONDS), set(ci_shards.modules()))

    def test_ci_matrix_matches_shard_names(self):
        text = CI.read_text(encoding="utf-8")
        m = re.search(r"(?m)^        shard: \[([^\]]*)\]$", text)
        self.assertIsNotNone(m, "matrix.shard list not found in ci.yml")
        self.assertEqual([s.strip() for s in m.group(1).split(",")], ci_shards.shard_names())

    def test_tests_stays_the_gating_job(self):
        text = CI.read_text(encoding="utf-8")
        self.assertIn("\n  tests:\n    name: Tests\n    needs: shard\n", text)
        self.assertIn("needs: tests", text)

    def test_verify_flags_missing_duplicate_and_unknown_modules(self):
        mods = ci_shards.modules()
        plan = ci_shards.plan(mods)
        with tempfile.TemporaryDirectory() as d:
            for name, ms in plan.items():
                (Path(d) / ("ran-%s.txt" % name)).write_text("# shard\n" + "\n".join(ms) + "\n")
            self.assertEqual(ci_shards.verify(Path(d)), [])
            core = Path(d) / "ran-core.txt"
            core.write_text(core.read_text() + plan["ui-1"][0] + "\n")
            self.assertTrue(ci_shards.verify(Path(d)))
            core.write_text("\n".join(plan["core"][1:]) + "\n")
            self.assertTrue(ci_shards.verify(Path(d)))
            core.write_text("\n".join(plan["core"] + ["test_nope"]) + "\n")
            self.assertTrue(ci_shards.verify(Path(d)))
            core.write_text("\n".join(plan["core"]) + "\n")
            (Path(d) / "ran-ui-4.txt").unlink()
            self.assertTrue(ci_shards.verify(Path(d)))


if __name__ == "__main__":
    unittest.main()
