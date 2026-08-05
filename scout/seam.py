"""Seam-test coverage: how much of a repo's QuPath API footprint is reachable
from a test.

The point of the whole tool's honest caveat is that static API diff catches
signatures, not semantics -- a same-signature QuPath method that changes
behaviour breaks you silently, and the only defence is a test that exercises
that seam. This module puts a number on it:

  seam coverage = (QuPath API symbols your production code calls that are
                   reachable from a test method) / (all QuPath API symbols your
                   production code calls)

Reachability is a static call-graph approximation: BFS from test methods over
internal (extension->extension) call edges; a production QuPath call is
"covered" if some reachable production method makes it.

Honest limitations (report them): virtual dispatch is resolved to the static
receiver type (overrides may be missed), and reflection / service-loader edges
are invisible. So a low number is a reliable alarm; a high number is
"probably", not a proof.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from .javap import Node, build_callgraph


@dataclass
class SeamResult:
    has_tests: bool
    total: int = 0
    covered: int = 0
    covered_syms: Set[str] = field(default_factory=set)
    uncovered_syms: Set[str] = field(default_factory=set)

    @property
    def pct(self) -> Optional[float]:
        if not self.has_tests or self.total == 0:
            return None
        return 100.0 * self.covered / self.total


def coverage_from_nodes(nodes: Dict[str, Node], has_tests: bool) -> SeamResult:
    """Pure BFS + coverage over a prebuilt call graph (separated for testing)."""
    prod_footprint: Set[str] = set()
    for n in nodes.values():
        if not n.is_test:
            prod_footprint |= n.api

    if not has_tests:
        return SeamResult(
            has_tests=False,
            total=len(prod_footprint),
            covered=0,
            uncovered_syms=set(prod_footprint),
        )

    # BFS from test methods over internal edges.
    reachable: Set[str] = set(k for k, n in nodes.items() if n.is_test)
    dq = deque(reachable)
    while dq:
        cur = nodes.get(dq.popleft())
        if cur is None:
            continue
        for callee in cur.internal:
            if callee not in reachable and callee in nodes:
                reachable.add(callee)
                dq.append(callee)

    covered: Set[str] = set()
    for key in reachable:
        n = nodes[key]
        if not n.is_test:
            covered |= n.api
    covered &= prod_footprint

    return SeamResult(
        has_tests=True,
        total=len(prod_footprint),
        covered=len(covered),
        covered_syms=covered,
        uncovered_syms=prod_footprint - covered,
    )


def analyze(
    main_dir: str, test_dir: Optional[str], api_classes: Set[str]
) -> SeamResult:
    dirs: List[str] = [main_dir] + ([test_dir] if test_dir else [])
    nodes: Dict[str, Node] = build_callgraph(dirs, api_classes)
    return coverage_from_nodes(nodes, has_tests=bool(test_dir))
