"""Deterministic controls for seam-coverage reachability and the migration
replacement heuristic -- no jars/classes needed."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scout.diff import ApiDiff  # noqa: E402
from scout.javap import Node  # noqa: E402
from scout.migrate import _suggest_replacement, build_tasks  # noqa: E402
from scout.report import RepoImpact  # noqa: E402
from scout.seam import coverage_from_nodes  # noqa: E402

S1 = "qupath.lib.X#a:()V"
S2 = "qupath.lib.X#b:()V"
S3 = "qupath.lib.X#c:()V"


def _graph():
    # T (test) -> P (prod, calls S1) -> Q (prod, calls S2);  R (prod, calls S3) unreachable
    T = Node(key="ext.FooTest#t:()V", cls="ext.FooTest", is_test=True)
    P = Node(key="ext.Foo#p:()V", cls="ext.Foo", is_test=False, api={S1})
    Q = Node(key="ext.Foo#q:()V", cls="ext.Foo", is_test=False, api={S2})
    R = Node(key="ext.Foo#r:()V", cls="ext.Foo", is_test=False, api={S3})
    T.internal = {P.key}
    P.internal = {Q.key}
    return {n.key: n for n in (T, P, Q, R)}


def test_seam_reachable_is_covered():
    res = coverage_from_nodes(_graph(), has_tests=True)
    assert res.total == 3
    assert res.covered == 2
    assert res.covered_syms == {S1, S2}
    assert res.uncovered_syms == {S3}  # R is unreachable from any test


def test_seam_no_tests_is_zero():
    res = coverage_from_nodes(_graph(), has_tests=False)
    assert res.has_tests is False
    assert res.covered == 0
    assert res.pct is None
    assert res.uncovered_syms == {S1, S2, S3}


def test_seam_lambda_edge_flows_coverage():
    # If P's QuPath call lives in a lambda body, an internal edge P -> lambda keeps it covered.
    T = Node(key="ext.FooTest#t:()V", cls="ext.FooTest", is_test=True)
    P = Node(key="ext.Foo#p:()V", cls="ext.Foo", is_test=False)
    Lam = Node(key="ext.Foo#lambda$p$0:()V", cls="ext.Foo", is_test=False, api={S1})
    T.internal = {P.key}
    P.internal = {Lam.key}  # this is what _link_lambdas adds in the real pipeline
    res = coverage_from_nodes({n.key: n for n in (T, P, Lam)}, has_tests=True)
    assert res.covered_syms == {S1}


def test_migration_suggests_same_name_overload():
    owner = "qupath.lib.common.GeneralTools"
    removed = "estimateImageSize:(II)J"
    added_overload = "estimateImageSize:(III)J"
    d = ApiDiff(old_label="a", new_label="b")
    d.added_members[owner] = {added_overload, "unrelated:()V"}
    msg = _suggest_replacement(owner, removed, d)
    assert added_overload in msg and "signature change" in msg


def test_migration_no_replacement_when_none():
    d = ApiDiff(old_label="a", new_label="b")
    msg = _suggest_replacement("qupath.lib.X", "gone:()V", d)
    assert "release notes" in msg


def test_build_tasks_orders_broken_before_deprecated():
    imp = RepoImpact(repo="demo")
    imp.broken = [
        {
            "owner": "o",
            "member": "m:()V",
            "reason": "member removed / signature changed",
            "call_sites": ["ext.A"],
        }
    ]
    imp.deprecated = [{"owner": "o", "member": "d:()V", "call_sites": ["ext.B"]}]
    d = ApiDiff(old_label="a", new_label="b")
    tasks = build_tasks(imp, d)
    assert [t["kind"] for t in tasks] == ["broken", "deprecated"]
    assert tasks[0]["priority"] == 1 and tasks[1]["priority"] == 2


if __name__ == "__main__":
    import traceback

    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception:
            failed += 1
            print(f"FAIL {fn.__name__}")
            traceback.print_exc()
    raise SystemExit(1 if failed else 0)
