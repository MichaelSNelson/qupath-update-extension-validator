"""Turn a repo's impact report into an agent-consumable migration runbook.

This does NOT rewrite code. It emits a `<repo>.MIGRATION.md` (ordered tasks with
call sites, suggested replacements, and explicit human review gates) plus a
`<repo>.tasks.json` an agent can iterate. The idea is that a maintainer -- often
not the original author -- hands the runbook to an agent (see AGENT_PROMPT.md),
which does the mechanical edits behind the gates; the maintainer reviews, tests,
and re-runs scout to confirm the footprint no longer hits removed API.
"""

from __future__ import annotations

import json
import os
from typing import Dict, List

from .diff import ApiDiff
from .report import RepoImpact, _member_pretty


def _suggest_replacement(owner: str, member: str, api_diff: ApiDiff) -> str:
    """Heuristic: a removed member whose name reappears on the same class is
    almost always a signature change -- surface the new overload(s)."""
    name = member.split(":", 1)[0]
    added = api_diff.added_members.get(owner, set())
    same_name = sorted(a for a in added if a.split(":", 1)[0] == name and a != member)
    if same_name:
        return "possible signature change; new overload(s) on same class: " + ", ".join(
            f"`{a}`" for a in same_name
        )
    return "no same-name replacement on this class; check the QuPath release notes / javadoc."


def build_tasks(impact: RepoImpact, api_diff: ApiDiff) -> List[dict]:
    tasks: List[dict] = []
    for b in impact.broken:
        tasks.append(
            {
                "kind": "broken",
                "priority": 1,
                "owner": b["owner"],
                "member": b["member"],
                "reason": b["reason"],
                "call_sites": b["call_sites"],
                "suggestion": _suggest_replacement(b["owner"], b["member"], api_diff),
            }
        )
    for d in impact.deprecated:
        tasks.append(
            {
                "kind": "deprecated",
                "priority": 2,
                "owner": d["owner"],
                "member": d["member"],
                "call_sites": d["call_sites"],
                "suggestion": "migrate off the deprecated API; check its javadoc @deprecated for the replacement.",
            }
        )
    return tasks


_GATES = """\
## How to use this runbook (human gates -- do not skip)

1. Work tasks top-down: **BROKEN** (won't compile) before **DEPRECATED**.
2. For each task, make the edit, then **re-run the repo's tests**.
3. When all BROKEN tasks are done, **compile against the new QuPath** and
   **re-run scout**: the BROKEN bucket for this repo must reach zero.
4. Review every diff yourself. A green compile means it *builds*, not that it
   *behaves* -- see the seam-coverage note below before trusting an untested seam.
5. Only then smoke-test the extension in QuPath.
"""


def render_migration_md(
    impact: RepoImpact, api_diff: ApiDiff, tasks: List[dict]
) -> str:
    L: List[str] = []
    L.append(f"# Migration runbook: {impact.repo}")
    L.append("")
    L.append(
        f"QuPath **{api_diff.old_label} -> {api_diff.new_label}**  |  "
        f"{len(impact.broken)} broken, {len(impact.deprecated)} deprecated"
    )
    L.append("")
    L.append(_GATES)
    L.append("")

    if impact.preflight:
        L.append("## 0. Toolchain preflight (fix first -- CI will fail otherwise)")
        for f in impact.preflight:
            L.append(f"- [ ] `{f}`")
        L.append("")

    broken = [t for t in tasks if t["kind"] == "broken"]
    dep = [t for t in tasks if t["kind"] == "deprecated"]

    L.append(f"## 1. BROKEN -- must fix ({len(broken)})")
    if not broken:
        L.append("_none_")
    for t in broken:
        L.append(f"- [ ] `{t['owner']}#{_member_pretty(t['member'])}` -- {t['reason']}")
        L.append(f"  - signature: `{t['member']}`")
        L.append(f"  - suggestion: {t['suggestion']}")
        if t["call_sites"]:
            L.append(f"  - fix at: {', '.join('`'+c+'`' for c in t['call_sites'])}")
    L.append("")

    L.append(f"## 2. DEPRECATED -- migrate ({len(dep)})")
    if not dep:
        L.append("_none detected_ (run scout with `--deprecations` to populate)")
    for t in dep:
        L.append(f"- [ ] `{t['owner']}#{_member_pretty(t['member'])}`")
        if t["call_sites"]:
            L.append(f"  - at: {', '.join('`'+c+'`' for c in t['call_sites'])}")
    L.append("")

    if impact.seam_total:
        note = (
            f"{impact.seam_pct:.0f}% of this repo's QuPath API footprint is reachable from a test "
            f"({impact.seam_covered}/{impact.seam_total})."
            if impact.seam_has_tests and impact.seam_pct is not None
            else "no compiled tests found -- 0% seam coverage."
        )
        L.append("## 3. Seam-coverage caveat")
        L.append(
            note
            + " The **uncovered** seams below compile fine but no test would catch a "
            "behavioural change in them -- treat edits near them with extra care and consider "
            "adding a characterization test."
        )
        for s in impact.top_uncovered_seams[:15]:
            L.append(f"  - `{s}`")
        L.append("")
    return "\n".join(L)


def write_migration(
    out_dir: str, impact: RepoImpact, api_diff: ApiDiff
) -> Dict[str, int]:
    os.makedirs(out_dir, exist_ok=True)
    tasks = build_tasks(impact, api_diff)
    with open(
        os.path.join(out_dir, f"{impact.repo}.MIGRATION.md"), "w", encoding="utf-8"
    ) as fh:
        fh.write(render_migration_md(impact, api_diff, tasks))
    with open(
        os.path.join(out_dir, f"{impact.repo}.tasks.json"), "w", encoding="utf-8"
    ) as fh:
        json.dump(
            {
                "repo": impact.repo,
                "old": api_diff.old_label,
                "new": api_diff.new_label,
                "tasks": tasks,
            },
            fh,
            indent=2,
        )
    return {"broken": len(impact.broken), "deprecated": len(impact.deprecated)}
