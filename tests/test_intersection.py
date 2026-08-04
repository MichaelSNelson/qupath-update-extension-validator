"""Deterministic positive control for the intersection logic.

The 0.6->0.7 backtest can't exercise the BROKEN path because QPSC's real QuPath
footprint happens to be stable across those versions. These hand-built indexes
prove the detector fires when a used symbol is removed / deprecated, and that a
new public member on a used class surfaces as an opportunity.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scout.diff import diff  # noqa: E402
from scout.javap import ApiIndex, Symbol  # noqa: E402
from scout.preflight import PreflightResult  # noqa: E402
from scout.report import assess  # noqa: E402

CLS = "qupath.lib.common.GeneralTools"
GONE = "getNameWithoutExtension:(Ljava/lang/String;)Ljava/lang/String;"
KEPT = "stripExtension:(Ljava/lang/String;)Ljava/lang/String;"
NEWM = "moveToTrash:(Ljava/io/File;)Z"


def _indexes():
    old = ApiIndex("old")
    old.members[CLS] = {GONE, KEPT}
    old.public_members[CLS] = {GONE, KEPT}
    new = ApiIndex("new")
    new.members[CLS] = {KEPT, NEWM}
    new.public_members[CLS] = {KEPT, NEWM}
    new.deprecated[CLS] = {KEPT}  # KEPT is newly deprecated in new
    return old, new


def _footprint(*members):
    return {
        f"{CLS}#{m}": Symbol(owner=CLS, member=m, sites={"qupath.ext.demo.Foo"})
        for m in members
    }


def test_removed_member_is_broken():
    old, new = _indexes()
    d = diff(old, new)
    imp = assess(
        "demo",
        _footprint(GONE, KEPT),
        d,
        used_added=True,
        preflight=PreflightResult(None),
    )
    broken = {b["member"] for b in imp.broken}
    assert GONE in broken, "removed member a repo calls must be flagged BROKEN"
    assert KEPT not in broken, "a still-present member must not be flagged broken"


def test_removed_class_is_broken():
    old, new = _indexes()
    new.members.pop(CLS)  # whole class removed
    new.public_members.pop(CLS, None)
    d = diff(old, new)
    imp = assess(
        "demo", _footprint(KEPT), d, used_added=True, preflight=PreflightResult(None)
    )
    assert imp.broken and imp.broken[0]["reason"] == "class removed"


def test_newly_deprecated_is_flagged():
    old, new = _indexes()
    d = diff(old, new)
    imp = assess(
        "demo", _footprint(KEPT), d, used_added=True, preflight=PreflightResult(None)
    )
    assert any(x["member"] == KEPT for x in imp.deprecated)


def test_added_public_member_is_opportunity():
    old, new = _indexes()
    d = diff(old, new)
    imp = assess(
        "demo", _footprint(KEPT), d, used_added=True, preflight=PreflightResult(None)
    )
    opp_members = {m for o in imp.opportunities for m in o["added"]}
    assert NEWM in opp_members, "a new public member on a used class is an opportunity"


def test_call_sites_preserved():
    old, new = _indexes()
    d = diff(old, new)
    imp = assess(
        "demo", _footprint(GONE), d, used_added=False, preflight=PreflightResult(None)
    )
    assert imp.broken[0]["call_sites"] == ["qupath.ext.demo.Foo"]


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
