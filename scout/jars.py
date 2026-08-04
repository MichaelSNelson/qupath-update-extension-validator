"""Resolve QuPath JAR sets from explicit paths, globs, or Gradle-cache coordinates."""

from __future__ import annotations

import glob
import logging
import os
from typing import List

logger = logging.getLogger(__name__)

_GRADLE_CACHE = os.path.expanduser("~/.gradle/caches/modules-2/files-2.1")


def from_coordinate(coord: str) -> List[str]:
    """Resolve 'group:artifact:version' to jar path(s) in the Gradle cache.

    The cache layout is <group>/<artifact>/<version>/<sha1>/<artifact>-<version>.jar.
    """
    parts = coord.split(":")
    if len(parts) != 3:
        raise ValueError(f"coordinate must be group:artifact:version, got {coord!r}")
    group, artifact, version = parts
    pattern = os.path.join(
        _GRADLE_CACHE, group, artifact, version, "*", f"{artifact}-{version}.jar"
    )
    hits = sorted(glob.glob(pattern))
    if not hits:
        logger.warning("no Gradle-cache jar for %s (looked under %s)", coord, pattern)
    return hits


def resolve(spec: dict) -> List[str]:
    """Resolve a jar-set spec.

    spec supports any of:
      coordinates: [ group:artifact:version, ... ]   # from the Gradle cache
      paths:       [ /abs/path.jar, /glob/*.jar ]     # explicit files or globs
    """
    out: List[str] = []
    for coord in spec.get("coordinates", []) or []:
        out.extend(from_coordinate(coord))
    for p in spec.get("paths", []) or []:
        p = os.path.expanduser(p)
        hits = sorted(glob.glob(p)) if any(c in p for c in "*?[") else [p]
        for h in hits:
            if os.path.exists(h):
                out.append(h)
            else:
                logger.warning("jar path not found: %s", h)
    # de-dup, keep order
    seen = set()
    uniq = []
    for j in out:
        if j not in seen:
            seen.add(j)
            uniq.append(j)
    return uniq
