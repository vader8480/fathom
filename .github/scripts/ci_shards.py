#!/usr/bin/env python3
"""Split ``tests/test*.py`` into CI jobs and prove every module ran in exactly one.

    ci_shards.py list SHARD                  print the modules of SHARD
    ci_shards.py run SHARD --record FILE     run them (unittest discovery rules) and record what ran
    ci_shards.py verify DIR                  check DIR's records: each module in exactly one shard

``core`` holds every module that is not ``test_ui_*``; the ``test_ui_*`` modules
are balanced over ``ui-1`` .. ``ui-N`` by ``UI_SECONDS`` (longest first, onto
the lightest shard). A module missing from ``UI_SECONDS`` counts as
``DEFAULT_UI_SECONDS``, so new suites land somewhere without editing this file.
The shard names must match the matrix in ``.github/workflows/ci.yml``; ``verify``
fails when a shard's record is missing.
"""

import argparse
import sys
import unittest
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"
PATTERN = "test*.py"
UI_PREFIX = "test_ui_"
UI_SHARDS = 4
DEFAULT_UI_SECONDS = 30

# Seconds per module on ubuntu-latest (CI run 49887366571); refresh when shards drift apart.
UI_SECONDS = {
    "test_ui_acceptance": 107, "test_ui_adm": 136, "test_ui_aim_acceptance": 20, "test_ui_aim_phase2": 20, "test_ui_assets": 20, "test_ui_assets_audit": 6, "test_ui_assets_contracts": 6, "test_ui_assets_locations": 6, "test_ui_assets_kits": 6, "test_ui_assets_maint": 6, "test_ui_assets_notify": 6, "test_ui_assistant": 36, "test_ui_datatable": 13,
    "test_ui_disc": 28, "test_ui_doc_import": 13, "test_ui_drawer": 3, "test_ui_entity": 10,
    "test_ui_explorer": 12, "test_ui_feedback": 6, "test_ui_files": 8, "test_ui_fp": 41,
    "test_ui_fp_annotations": 32, "test_ui_home": 22, "test_ui_home_gallery": 26, "test_ui_ins": 56,
    "test_ui_inv": 50, "test_ui_knox_current": 15, "test_ui_ledwall": 14, "test_ui_mfa": 7, "test_ui_model_lookup": 10, "test_ui_oidc": 7, "test_ui_pdev": 21,
    "test_ui_photo_import": 16, "test_ui_proom": 60, "test_ui_pt": 29, "test_ui_pt_knox": 19,
    "test_ui_pv": 36, "test_ui_pv_frames": 36, "test_ui_rack_export": 5, "test_ui_rack_palette": 12,
    "test_ui_rk": 47, "test_ui_rk_elev": 72, "test_ui_rk_landing": 68, "test_ui_rk_page": 35,
    "test_ui_rk_regress": 59, "test_ui_rooms_nav": 24, "test_ui_router": 13, "test_ui_scenes": 42, "test_ui_sch": 64,
    "test_ui_search": 8, "test_ui_shelf": 12, "test_ui_shell": 53, "test_ui_sop": 16,
    "test_ui_states_admin": 55, "test_ui_states_canvas": 81, "test_ui_states_entity": 70,
    "test_ui_states_lists": 54, "test_ui_states_shell": 57, "test_ui_swap": 9, "test_ui_tour": 12,
    "test_ui_wizard": 9,
}


def modules(tests_dir: Path = TESTS) -> List[str]:
    return sorted(p.stem for p in tests_dir.glob(PATTERN) if p.is_file())


def shard_names(ui_shards: int = UI_SHARDS) -> List[str]:
    return ["core"] + ["ui-%d" % (i + 1) for i in range(ui_shards)]


def plan(mods: List[str], ui_shards: int = UI_SHARDS) -> Dict[str, List[str]]:
    shards = {name: [] for name in shard_names(ui_shards)}  # type: Dict[str, List[str]]
    load = {name: 0 for name in shards}
    ui = [m for m in mods if m.startswith(UI_PREFIX)]
    shards["core"] = [m for m in mods if not m.startswith(UI_PREFIX)]
    for m in sorted(ui, key=lambda m: (-UI_SECONDS.get(m, DEFAULT_UI_SECONDS), m)):
        target = min(shard_names(ui_shards)[1:], key=lambda n: (load[n], n))
        shards[target].append(m)
        load[target] += UI_SECONDS.get(m, DEFAULT_UI_SECONDS)
    return {name: sorted(ms) for name, ms in shards.items()}


def shard_modules(shard: str) -> List[str]:
    shards = plan(modules())
    if shard not in shards:
        sys.exit("unknown shard %r; expected one of %s" % (shard, ", ".join(shards)))
    return shards[shard]


def run(shard: str, record: Path) -> int:
    mods = shard_modules(shard)
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for m in mods:
        suite.addTests(loader.discover(str(TESTS), pattern=m + ".py", top_level_dir=str(TESTS)))
    print("shard %s: %d modules, %d tests" % (shard, len(mods), suite.countTestCases()), file=sys.stderr, flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("\n".join(["# shard %s tests=%d" % (shard, result.testsRun)] + mods) + "\n", encoding="utf-8")
    return 0 if result.wasSuccessful() and result.testsRun > 0 else 1


def verify(records_dir: Path) -> List[str]:
    """Problems with the shard records in ``records_dir`` (empty when coverage is exact)."""
    expected = set(modules())
    seen = {}  # type: Dict[str, str]
    problems = []
    for shard in shard_names():
        path = records_dir / ("ran-%s.txt" % shard)
        if not path.exists():
            problems.append("no record from shard %s (%s)" % (shard, path.name))
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            m = line.strip()
            if not m or m.startswith("#"):
                continue
            if m in seen:
                problems.append("%s ran in both %s and %s" % (m, seen[m], shard))
            seen[m] = shard
    problems += ["%s did not run in any shard" % m for m in sorted(expected - set(seen))]
    problems += ["%s ran but is not in tests/" % m for m in sorted(set(seen) - expected)]
    return problems


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("shard")
    r = sub.add_parser("run")
    r.add_argument("shard")
    r.add_argument("--record", type=Path, required=True)
    sub.add_parser("verify").add_argument("records_dir", type=Path)
    args = ap.parse_args(argv)
    if args.cmd == "list":
        print("\n".join(shard_modules(args.shard)))
        return 0
    if args.cmd == "run":
        return run(args.shard, args.record)
    problems = verify(args.records_dir)
    for p in problems:
        print("::error title=Test shard coverage::%s" % p)
    if not problems:
        print("all %d test modules ran in exactly one shard" % len(modules()))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
