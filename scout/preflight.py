"""Build-toolchain preflight: catch the non-API breakage a version bump can cause.

The failure that actually bit QPSC on QuPath 0.7.0 was the convention plugin newly
requiring a Java 25 toolchain, which killed Java-21-only CI. Static API diff never
sees this, so we grep the build files and CI workflows for a JDK mismatch against the
`required_jdk` configured for the target QuPath version.
"""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional

_JAVA_VERSION_RE = re.compile(r"java-version:\s*['\"]?(\d+)", re.IGNORECASE)
_LANG_VERSION_RE = re.compile(r"languageVersion.*?(\d{2})")
_JAVAVERSION_ENUM_RE = re.compile(r"JavaVersion\.VERSION_(\d+)")


@dataclass
class PreflightResult:
    required_jdk: Optional[int]
    findings: List[str] = field(default_factory=list)  # human-readable mismatch lines

    @property
    def ok(self) -> bool:
        return not self.findings


def _scan_file(path: str, required: int, findings: List[str]) -> None:
    try:
        text = open(path, "r", encoding="utf-8", errors="replace").read()
    except OSError:
        return
    rel = path
    for rx, label in (
        (_JAVA_VERSION_RE, "CI java-version"),
        (_LANG_VERSION_RE, "gradle languageVersion"),
        (_JAVAVERSION_ENUM_RE, "JavaVersion.VERSION_"),
    ):
        for m in rx.finditer(text):
            found = int(m.group(1))
            if found < required:
                line_no = text[: m.start()].count("\n") + 1
                findings.append(
                    f"{rel}:{line_no}: {label} = {found}, target QuPath needs >= {required}"
                )


def run(
    repo_path: str,
    required_jdk: Optional[int],
    workflows_glob: str = ".github/workflows/*.yml",
    build_files=("build.gradle.kts", "build.gradle", "settings.gradle.kts"),
) -> PreflightResult:
    res = PreflightResult(required_jdk=required_jdk)
    if not required_jdk:
        return res
    targets: List[str] = []
    targets += glob.glob(os.path.join(repo_path, workflows_glob))
    targets += glob.glob(os.path.join(repo_path, ".github/workflows/*.yaml"))
    for bf in build_files:
        p = os.path.join(repo_path, bf)
        if os.path.exists(p):
            targets.append(p)
    for t in targets:
        _scan_file(t, required_jdk, res.findings)
    return res
