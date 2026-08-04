"""Intersect a repo's footprint with the API diff and render impact reports."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List

from .diff import ApiDiff
from .javap import Symbol
from .preflight import PreflightResult


@dataclass
class RepoImpact:
    repo: str
    broken: List[dict] = field(default_factory=list)
    deprecated: List[dict] = field(default_factory=list)
    opportunities: List[dict] = field(default_factory=list)
    preflight: List[str] = field(default_factory=list)
    footprint_size: int = 0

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
            }
            for imp in impacts
        ],
    }
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)

    # A single roll-up the reader opens first.
    L = [f"# QuPath upgrade impact: {api_diff.old_label} -> {api_diff.new_label}", ""]
    L.append("| Repo | Footprint | Broken | Deprecated | Opportunities | Preflight |")
    L.append("|---|---:|---:|---:|---:|---:|")
    for imp in sorted(impacts, key=lambda i: (-i.must_fix, i.repo)):
        L.append(
            f"| [{imp.repo}]({imp.repo}.md) | {imp.footprint_size} | {len(imp.broken)} | {len(imp.deprecated)} | {len(imp.opportunities)} | {len(imp.preflight)} |"
        )
    L.append("")
    with open(os.path.join(out_dir, "SUMMARY.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))
