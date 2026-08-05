"""qupath-upgrade-scout CLI.

    python3 -m scout --config config.yaml [--repo NAME ...] [--deprecations]

Builds a QuPath API diff (old -> new) once, then intersects each target repo's
API footprint with it, writing per-repo Markdown impact reports + SUMMARY.md.
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import List

from . import config as cfg
from . import jars, preflight
from .diff import diff
from .javap import build_api_index, footprint
from .report import assess, write_reports


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="scout", description="QuPath extension upgrade impact scout"
    )
    ap.add_argument("--config", required=True, help="path to config.yaml / config.json")
    ap.add_argument(
        "--repo",
        action="append",
        default=None,
        help="only scan these repo name(s); repeatable",
    )
    ap.add_argument(
        "--deprecations",
        action="store_true",
        help="also scan for newly-deprecated API (slower javap -v pass)",
    )
    ap.add_argument(
        "--no-opportunities",
        action="store_true",
        help="skip the added-API opportunity bucket",
    )
    ap.add_argument(
        "--seam",
        action="store_true",
        help="compute seam-test coverage (how much of each footprint is reachable from a test)",
    )
    ap.add_argument(
        "--migrate",
        action="store_true",
        help="also emit an agent-consumable <repo>.MIGRATION.md + tasks.json per repo",
    )
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING, format="%(message)s"
    )

    conf = cfg.load(args.config)
    want_dep = args.deprecations or conf.deprecations

    old_jars = jars.resolve(conf.old)
    new_jars = jars.resolve(conf.new)
    if not old_jars or not new_jars:
        print(
            "ERROR: could not resolve old/new QuPath jars; check config coordinates/paths.",
            file=sys.stderr,
        )
        return 2
    print(f"Old QuPath jars ({conf.old_label}): {len(old_jars)}")
    print(f"New QuPath jars ({conf.new_label}): {len(new_jars)}")

    print("Building API indexes (javap)...")
    old_idx = build_api_index(old_jars, conf.old_label, conf.packages, want_dep)
    new_idx = build_api_index(new_jars, conf.new_label, conf.packages, want_dep)
    api_diff = diff(old_idx, new_idx)
    api_diff.old_label, api_diff.new_label = conf.old_label, conf.new_label
    print(
        f"API diff: {len(api_diff.removed_classes)} removed classes, "
        f"{sum(len(v) for v in api_diff.removed_members.values())} removed/changed members, "
        f"{sum(len(v) for v in api_diff.added_members.values())} added members, "
        f"{sum(len(v) for v in api_diff.deprecated_members.values())} newly deprecated."
    )

    api_classes = new_idx.classes | old_idx.classes

    selected = conf.repos
    if args.repo:
        want = set(args.repo)
        selected = [r for r in conf.repos if r.name in want]
        if not selected:
            print(
                f"ERROR: none of {sorted(want)} match configured repos.",
                file=sys.stderr,
            )
            return 2

    impacts = []
    import os

    for r in selected:
        if not os.path.isdir(r.classes_path):
            print(
                f"  ! {r.name}: no compiled classes at {r.classes_path} -- run its gradle compileJava first; skipping."
            )
            continue
        syms = footprint(r.classes_path, api_classes)
        pf = preflight.run(r.path, conf.required_jdk, r.workflows)
        seam_result = None
        if args.seam:
            from .seam import analyze as seam_analyze

            seam_result = seam_analyze(r.classes_path, r.tests_path, api_classes)
        imp = assess(
            r.name,
            syms,
            api_diff,
            used_added=not args.no_opportunities,
            preflight=pf,
            seam=seam_result,
        )
        impacts.append(imp)
        seam_str = ""
        if args.seam:
            seam_str = (
                f"  seam={imp.seam_pct:.0f}%"
                if imp.seam_pct is not None
                else "  seam=0%(no tests)"
            )
        print(
            f"  {r.name}: footprint={imp.footprint_size}  broken={len(imp.broken)}  "
            f"deprecated={len(imp.deprecated)}  opp={len(imp.opportunities)}  preflight={len(imp.preflight)}{seam_str}"
        )

    if not impacts:
        print("No repos scanned (nothing compiled?).", file=sys.stderr)
        return 1

    write_reports(conf.output, impacts, api_diff)
    if args.migrate:
        from .migrate import write_migration

        for imp in impacts:
            write_migration(conf.output, imp, api_diff)
        print("Migration runbooks written (<repo>.MIGRATION.md + tasks.json).")
    print(f"\nReports written to {conf.output}  (open SUMMARY.md)")
    total_broken = sum(len(i.broken) for i in impacts)
    return 1 if total_broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
