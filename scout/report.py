"""Intersect a repo's footprint with the API diff and render impact reports."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .diff import ApiDiff
from .javap import Symbol
from .preflight import PreflightResult
from .seam import SeamResult


@dataclass
class RepoImpact:
    repo: str
    broken: List[dict] = field(default_factory=list)
    deprecated: List[dict] = field(default_factory=list)
    opportunities: List[dict] = field(default_factory=list)
    preflight: List[str] = field(default_factory=list)
    footprint_size: int = 0
    # Seam-test coverage (populated when --seam is on)
    seam_has_tests: bool = False
    seam_total: int = 0
    seam_covered: int = 0
    seam_pct: Optional[float] = None
    top_uncovered_seams: List[str] = field(default_factory=list)

    @property
    def must_fix(self) -> int:
        return len(self.broken)


def _member_pretty(member: str) -> str:
    # "name:(Ldesc;)Lret;" -> "name(...)"; keep it compact for the report.
    name = member.split(":", 1)[0]
    return name


def assess(
    repo: str,
    symbols: Dict[str, Symbol],
    api_diff: ApiDiff,
    used_added: bool,
    preflight: PreflightResult,
    seam: Optional[SeamResult] = None,
) -> RepoImpact:
    impact = RepoImpact(repo=repo, footprint_size=len(symbols))
    used_owners = {s.owner for s in symbols.values()}

    for sym in symbols.values():
        if api_diff.is_removed(sym.owner, sym.member):
            reason = (
                "class removed"
                if sym.owner in api_diff.removed_classes
                else "member removed / signature changed"
            )
            impact.broken.append(
                {
                    "owner": sym.owner,
                    "member": sym.member,
                    "reason": reason,
                    "call_sites": sorted(sym.sites),
                }
            )
        elif api_diff.is_deprecated(sym.owner, sym.member):
            impact.deprecated.append(
                {
                    "owner": sym.owner,
                    "member": sym.member,
                    "call_sites": sorted(sym.sites),
                }
            )

    if used_added:
        for owner in sorted(used_owners):
            added = api_diff.added_members.get(owner)
            if added:
                impact.opportunities.append(
                    {
                        "owner": owner,
                        "added": sorted(added),
                    }
                )

    impact.preflight = list(preflight.findings)
    impact.broken.sort(key=lambda b: (b["owner"], b["member"]))

    if seam is not None:
        impact.seam_has_tests = seam.has_tests
        impact.seam_total = seam.total
        impact.seam_covered = seam.covered
        impact.seam_pct = seam.pct
        # Rank uncovered seams by how many production call sites depend on them.
        site_count = {s.key: len(s.sites) for s in symbols.values()}
        impact.top_uncovered_seams = sorted(
            seam.uncovered_syms, key=lambda k: (-site_count.get(k, 0), k)
        )

    return impact


def render_markdown(impact: RepoImpact, api_diff: ApiDiff) -> str:
    L: List[str] = []
    L.append(f"# Upgrade impact: {impact.repo}")
    L.append("")
    L.append(
        f"QuPath **{api_diff.old_label} -> {api_diff.new_label}**  |  API footprint: {impact.footprint_size} symbols"
    )
    L.append("")
    L.append(f"- **{len(impact.broken)}** broken (must fix)")
    L.append(f"- **{len(impact.deprecated)}** newly deprecated")
    L.append(f"- **{len(impact.opportunities)}** classes with new API you might adopt")
    L.append(f"- **{len(impact.preflight)}** toolchain preflight finding(s)")
    if impact.seam_total:
        if impact.seam_has_tests and impact.seam_pct is not None:
            L.append(
                f"- **{impact.seam_pct:.0f}%** seam-test coverage "
                f"({impact.seam_covered}/{impact.seam_total} QuPath seams reachable from a test)"
            )
        else:
            L.append("- **0%** seam-test coverage (no compiled tests found)")
    L.append("")

    if impact.seam_total and impact.top_uncovered_seams:
        L.append("## SEAM RISK -- QuPath API you depend on that no test reaches")
        L.append(
            "_A behavioural change in these (same signature, different behaviour) would not be "
            "caught by your tests. Ranked by number of production call sites._"
        )
        for s in impact.top_uncovered_seams[:25]:
            L.append(f"- `{s}`")
        if len(impact.top_uncovered_seams) > 25:
            L.append(f"- ...and {len(impact.top_uncovered_seams) - 25} more")
        L.append("")

    if impact.preflight:
        L.append("## Toolchain preflight")
        for f in impact.preflight:
            L.append(f"- `{f}`")
        L.append("")

    L.append("## BROKEN -- must fix")
    if not impact.broken:
        L.append("_none_")
    else:
        for b in impact.broken:
            L.append(f"- `{b['owner']}#{_member_pretty(b['member'])}` -- {b['reason']}")
            L.append(f"  - `{b['member']}`")
            if b["call_sites"]:
                L.append(
                    f"  - call sites: {', '.join('`'+c+'`' for c in b['call_sites'])}"
                )
    L.append("")

    L.append("## DEPRECATED -- migrate")
    if not impact.deprecated:
        L.append(
            "_none detected_ (deprecation scan is opt-in; run with `--deprecations`)"
        )
    else:
        for d in impact.deprecated:
            L.append(f"- `{d['owner']}#{_member_pretty(d['member'])}`")
            if d["call_sites"]:
                L.append(
                    f"  - call sites: {', '.join('`'+c+'`' for c in d['call_sites'])}"
                )
    L.append("")

    L.append("## OPPORTUNITY -- new API on classes you already use")
    if not impact.opportunities:
        L.append("_none_")
    else:
        for o in impact.opportunities:
            L.append(f"- `{o['owner']}` gained {len(o['added'])} member(s):")
            for a in o["added"][:40]:
                L.append(f"  - `{_member_pretty(a)}`  `{a}`")
            if len(o["added"]) > 40:
                L.append(f"  - ...and {len(o['added']) - 40} more")
    L.append("")
    return "\n".join(L)


def write_reports(out_dir: str, impacts: List[RepoImpact], api_diff: ApiDiff) -> None:
    os.makedirs(out_dir, exist_ok=True)
    for imp in impacts:
        path = os.path.join(out_dir, f"{imp.repo}.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(render_markdown(imp, api_diff))

    summary = {
        "old": api_diff.old_label,
        "new": api_diff.new_label,
        "repos": [
            {
                "repo": imp.repo,
                "footprint": imp.footprint_size,
                "broken": len(imp.broken),
                "deprecated": len(imp.deprecated),
                "opportunities": len(imp.opportunities),
                "preflight": len(imp.preflight),
                "seam_pct": (
                    round(imp.seam_pct, 1) if imp.seam_pct is not None else None
                ),
                "seam_covered": imp.seam_covered,
                "seam_total": imp.seam_total,
            }
            for imp in impacts
        ],
    }
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    def _seam_cell(imp: RepoImpact) -> str:
        if not imp.seam_total:
            return "-"
        if imp.seam_has_tests and imp.seam_pct is not None:
            return f"{imp.seam_pct:.0f}% ({imp.seam_covered}/{imp.seam_total})"
        return f"0% (0/{imp.seam_total})"

    # A single roll-up the reader opens first.
    L = [f"# QuPath upgrade impact: {api_diff.old_label} -> {api_diff.new_label}", ""]
    L.append(
        "| Repo | Footprint | Broken | Deprecated | Opportunities | Preflight | Seam cov. |"
    )
    L.append("|---|---:|---:|---:|---:|---:|---:|")
    for imp in sorted(impacts, key=lambda i: (-i.must_fix, i.repo)):
        L.append(
            f"| [{imp.repo}]({imp.repo}.md) | {imp.footprint_size} | {len(imp.broken)} | {len(imp.deprecated)} | {len(imp.opportunities)} | {len(imp.preflight)} | {_seam_cell(imp)} |"
        )
    L.append("")
    with open(os.path.join(out_dir, "SUMMARY.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))
