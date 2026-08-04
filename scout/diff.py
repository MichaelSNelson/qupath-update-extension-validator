"""Diff two QuPath API indexes into removed / added / removed-class / deprecated sets."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Set

from .javap import ApiIndex


@dataclass
class ApiDiff:
    old_label: str
    new_label: str
    removed_classes: Set[str] = field(default_factory=set)
    # class -> members present in old but not new (removals + signature changes)
    removed_members: Dict[str, Set[str]] = field(default_factory=dict)
    # class -> members present in new but not old (additions)
    added_members: Dict[str, Set[str]] = field(default_factory=dict)
    # class -> members newly deprecated in the new index
    deprecated_members: Dict[str, Set[str]] = field(default_factory=dict)

    def is_removed(self, owner: str, member: str) -> bool:
        return owner in self.removed_classes or member in self.removed_members.get(
            owner, set()
        )

    def is_deprecated(self, owner: str, member: str) -> bool:
        return member in self.deprecated_members.get(owner, set())


def diff(old: ApiIndex, new: ApiIndex) -> ApiDiff:
    d = ApiDiff(old_label=old.version_label, new_label=new.version_label)
    d.removed_classes = old.classes - new.classes

    for cls, old_members in old.members.items():
        if cls not in new.members:
            continue  # whole-class removal is tracked separately
        new_members = new.members[cls]
        gone = old_members - new_members
        if gone:
            d.removed_members[cls] = gone

    # Opportunities: public/protected, non-synthetic members added on classes that
    # already existed (so they are candidates to adopt on a class we may already use).
    for cls, new_pub in new.public_members.items():
        old_members = old.members.get(cls)
        if old_members is None:
            continue  # brand-new class -- not an "opportunity on a class we use" seed
        added = new_pub - old_members
        if added:
            d.added_members[cls] = added

    # Members deprecated in the new index that were not deprecated in the old.
    for cls, dep in new.deprecated.items():
        prior = old.deprecated.get(cls, set())
        newly = dep - prior
        if newly:
            d.deprecated_members[cls] = newly

    return d
