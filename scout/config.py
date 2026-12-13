"""Load and normalize the scout config (YAML or JSON)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class RepoSpec:
    name: str
    path: str
    classes: str = (
        "build/classes/java/main"  # relative to path, or an absolute dir/jar-glob
    )
    tests: str = "build/classes/java/test"  # relative to path; for seam coverage
    workflows: str = ".github/workflows/*.yml"

    @property
    def classes_path(self) -> str:
        return (
            self.classes
            if os.path.isabs(self.classes)
            else os.path.join(self.path, self.classes)
        )

    @property
    def tests_path(self) -> Optional[str]:
        p = (
            self.tests
            if os.path.isabs(self.tests)
            else os.path.join(self.path, self.tests)
        )
        return p if os.path.isdir(p) else None


@dataclass
class Config:
    old: dict
    new: dict
    repos: List[RepoSpec]
    packages: List[str] = field(default_factory=lambda: ["qupath/"])
    required_jdk: Optional[int] = None
    deprecations: bool = False
    output: str = "./reports"
    old_label: str = "old"
    new_label: str = "new"


def load(path: str) -> Config:
    with open(path, "r", encoding="utf-8") as fh:
        if path.endswith((".yaml", ".yml")):
            import yaml  # PyYAML; falls back to JSON below if unavailable

            data = yaml.safe_load(fh)
        else:
            data = json.load(fh)

    base = os.path.dirname(os.path.abspath(path))
    repos = []
    for r in data["repos"]:
        rp = r["path"]
        rp = rp if os.path.isabs(rp) else os.path.normpath(os.path.join(base, rp))
        repos.append(
            RepoSpec(
                name=r["name"],
                path=rp,
                classes=r.get("classes", "build/classes/java/main"),
                tests=r.get("tests", "build/classes/java/test"),
                workflows=r.get("workflows", ".github/workflows/*.yml"),
            )
        )

    for side in ("old", "new"):
        paths = data[side].get("paths") or []
        data[side]["paths"] = [
            (
                q
                if os.path.isabs(os.path.expanduser(q))
                else os.path.normpath(os.path.join(base, q))
            )
            for q in paths
        ]

    prefixes = data.get("packages", ["qupath."])
    # normalize to slash form for jar scanning
    prefixes = [p.replace(".", "/") if not p.endswith("/") else p for p in prefixes]
    prefixes = [p if p.endswith("/") else p + "/" for p in prefixes]

    return Config(
        old=data["old"],
        new=data["new"],
        repos=repos,
        packages=prefixes,
        required_jdk=data.get("required_jdk"),
        deprecations=bool(data.get("deprecations", False)),
        output=(
            data.get("output", "./reports")
            if os.path.isabs(data.get("output", "./reports"))
            else os.path.normpath(os.path.join(base, data.get("output", "./reports")))
        ),
        old_label=str(data["old"].get("label", "old")),
        new_label=str(data["new"].get("label", "new")),
    )
