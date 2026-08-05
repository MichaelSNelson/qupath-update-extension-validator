"""javap-backed extraction of QuPath API indexes and per-repo API footprints.

Everything here shells out to the JDK's own `javap`, so the only runtime
dependency is a JDK on the PATH -- no third-party API-diff library to vendor.

Two products:

- build_api_index(jars)  -> {class -> set("name:descriptor")} for the QuPath
  library JARs of one version. Optionally flags deprecated members.
- footprint(classes_dir) -> set of "owner#name:descriptor" symbols that a
  compiled extension references, restricted (by the caller) to symbols whose
  owner is a known QuPath API class.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import zipfile
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set

logger = logging.getLogger(__name__)

# A referenced symbol in `javap -c` output, e.g.
#   // Method qupath/lib/common/GeneralTools.stripExtension:(Ljava/lang/String;)Ljava/lang/String;
_REF_RE = re.compile(r"//\s+(?:Method|InterfaceMethod|Field|class)\s+(qupath\S+)")
# The `descriptor:` line printed by `javap -s` / `-v` under each member.
_DESC_RE = re.compile(r"^\s*descriptor:\s+(\S+)")


@dataclass
class ApiIndex:
    """Public/protected API surface of one QuPath version."""

    version_label: str
    # class FQCN (dotted) -> set of "name:descriptor" member keys (all, incl. private/synthetic)
    members: Dict[str, Set[str]] = field(default_factory=dict)
    # class FQCN -> public/protected, non-synthetic members (adoptable API surface)
    public_members: Dict[str, Set[str]] = field(default_factory=dict)
    # class FQCN -> set of deprecated member keys (subset of members)
    deprecated: Dict[str, Set[str]] = field(default_factory=dict)

    @property
    def classes(self) -> Set[str]:
        return set(self.members.keys())


def _run(cmd: List[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 and not proc.stdout:
        logger.debug(
            "javap failed (%s): %s", proc.returncode, proc.stderr.strip()[:300]
        )
    return proc.stdout


def _chunk(seq: List[str], n: int) -> Iterable[List[str]]:
    for i in range(0, len(seq), n):
        yield seq[i : i + n]


def classes_in_jar(jar: str, prefixes: Iterable[str]) -> List[str]:
    """FQCNs inside `jar` whose internal name starts with one of `prefixes`
    (slash form, e.g. 'qupath/'). Inner classes are kept."""
    pref = tuple(prefixes)
    out: List[str] = []
    with zipfile.ZipFile(jar) as zf:
        for name in zf.namelist():
            if not name.endswith(".class"):
                continue
            if name.endswith("module-info.class") or name.endswith(
                "package-info.class"
            ):
                continue
            if not name.startswith(pref):
                continue
            out.append(name[:-6].replace("/", "."))
    return out


def _member_name(sig_line: str, class_simple: str, class_fqcn: str) -> Optional[str]:
    """Extract the member name from a javap readable declaration line."""
    line = sig_line.strip().rstrip(";").strip()
    if not line or line.endswith("}") or line.endswith("{"):
        return None
    if "(" in line:  # method or constructor
        left = line.split("(", 1)[0]
        toks = left.split()
        if not toks:
            return None
        name = toks[-1]
        # Constructors print as the (possibly qualified) class name -> <init>.
        if name in (class_simple, class_fqcn):
            return "<init>"
        return name
    # field: name is the last token
    toks = line.split()
    if len(toks) < 2:
        return None
    return toks[-1]


def _is_synthetic(name: str) -> bool:
    return (
        "$" in name
        or name == "<clinit>"
        or name.startswith("lambda$")
        or name.startswith("access$")
    )


def _parse_javap(text: str, want_deprecated: bool) -> Dict[str, Dict[str, object]]:
    """Parse `javap -p -s` (or `-v`) output covering one or more classes.

    Returns {class_fqcn: {"members", "public_members", "deprecated"}} as name:desc sets.
    """
    result: Dict[str, Dict[str, object]] = {}
    cur_class: Optional[str] = None
    cur_simple = ""
    prev_sig_line = ""
    pending_name: Optional[str] = None  # member awaiting its descriptor
    members: Set[str] = set()
    public_members: Set[str] = set()
    deprecated: Set[str] = set()
    saw_dep_marker = False  # deprecation seen in the current member block

    class_hdr = re.compile(r"(?:class|interface)\s+([\w.$]+)")

    def flush_class():
        nonlocal members, public_members, deprecated
        if cur_class is not None:
            result[cur_class] = {
                "members": members,
                "public_members": public_members,
                "deprecated": deprecated,
            }
        members = set()
        public_members = set()
        deprecated = set()

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()

        # New top-level class/interface declaration (ends with '{').
        if stripped.endswith("{") and (
            " class " in f" {stripped} "
            or " interface " in f" {stripped} "
            or stripped.startswith("class ")
            or stripped.startswith("interface ")
        ):
            m = class_hdr.search(stripped)
            if m and not stripped.startswith("descriptor"):
                flush_class()
                cur_class = m.group(1)
                cur_simple = cur_class.split(".")[-1].split("$")[-1]
                prev_sig_line = ""
                pending_name = None
                saw_dep_marker = False
                continue

        dm = _DESC_RE.match(line)
        if dm and cur_class is not None:
            desc = dm.group(1)
            name = _member_name(prev_sig_line, cur_simple, cur_class)
            if name:
                key = f"{name}:{desc}"
                members.add(key)
                # Adoptable API = public/protected and not a compiler synthetic.
                first = prev_sig_line.split(None, 1)[0] if prev_sig_line.strip() else ""
                if first in ("public", "protected") and not _is_synthetic(name):
                    public_members.add(key)
                pending_name = key
                saw_dep_marker = False
            continue

        if want_deprecated and cur_class is not None and pending_name is not None:
            if "Deprecated:" in stripped or "Ljava/lang/Deprecated;" in stripped:
                if not saw_dep_marker:
                    deprecated.add(pending_name)
                    saw_dep_marker = True

        # Remember the last non-empty, non-attribute line as a candidate signature.
        if stripped and not stripped.startswith(
            (
                "descriptor:",
                "flags:",
                "Code:",
                "Constant",
                "//",
                "#",
                "Signature:",
                "Deprecated:",
                "Runtime",
                "Exceptions:",
                "line ",
                "stack=",
                "LineNumber",
                "Local",
            )
        ):
            prev_sig_line = stripped

    flush_class()
    return result


def _scan_deprecations(
    jar: str, names: List[str], chunk_size: int
) -> Dict[str, Set[str]]:
    """Best-effort per-member deprecation scan via `javap -v`.

    Kept separate from the core `-p -s` index so verbose-output quirks can never
    zero out the member index. A member is flagged deprecated when the
    `java.lang.Deprecated` annotation (or a `Deprecated: true` attribute) appears
    inside its block. Gating on a pending member skips the decoy `Ljava/lang/Deprecated;`
    entries in the constant pool (which precede the methods section).
    """
    dep: Dict[str, Set[str]] = {}
    cur_class: Optional[str] = None
    cur_simple = ""
    prev_sig_line = ""
    pending: Optional[str] = None
    # In `-v`, the class declaration line has no trailing `{` (the constant pool
    # sits between it and the brace), so anchor on the modifier+keyword pattern.
    class_hdr = re.compile(
        r"^(?:(?:public|private|protected|final|abstract|static|sealed|non-sealed)\s+)*(?:class|interface|enum|record|@interface)\s+([\w.$]+)"
    )
    for group in _chunk(names, chunk_size):
        text = _run(["javap", "-cp", jar, "-v", *group])
        for raw in text.splitlines():
            s = raw.strip()
            m = class_hdr.match(s)
            if m:
                cur_class = m.group(1)
                cur_simple = cur_class.split(".")[-1].split("$")[-1]
                prev_sig_line = ""
                pending = None
                continue
            dm = _DESC_RE.match(raw)
            if dm and cur_class is not None:
                name = _member_name(prev_sig_line, cur_simple, cur_class)
                pending = f"{name}:{dm.group(1)}" if name else None
                continue
            if (
                pending
                and cur_class is not None
                and ("java.lang.Deprecated" in s or s == "Deprecated: true")
            ):
                dep.setdefault(cur_class, set()).add(pending)
                pending = None
                continue
            if s and not s.startswith(
                (
                    "descriptor:",
                    "flags:",
                    "Code:",
                    "#",
                    "//",
                    "stack=",
                    "Constant",
                    "Runtime",
                    "Signature:",
                    "Exceptions:",
                    "Deprecated:",
                    "line ",
                    "LineNumber",
                    "Local",
                    "0:",
                    "java.lang.Deprecated",
                )
            ):
                prev_sig_line = s
    return dep


def build_api_index(
    jars: List[str],
    version_label: str,
    prefixes: Iterable[str] = ("qupath/",),
    want_deprecated: bool = False,
    chunk_size: int = 200,
) -> ApiIndex:
    """Disassemble every QuPath class across `jars` into an API index."""
    idx = ApiIndex(version_label=version_label)
    for jar in jars:
        if not os.path.exists(jar):
            logger.warning("jar not found, skipping: %s", jar)
            continue
        names = classes_in_jar(jar, prefixes)
        logger.info(
            "[%s] %d classes in %s", version_label, len(names), os.path.basename(jar)
        )
        for group in _chunk(names, chunk_size):
            text = _run(["javap", "-cp", jar, "-p", "-s", *group])
            parsed = _parse_javap(text, want_deprecated=False)
            for cls, data in parsed.items():
                idx.members.setdefault(cls, set()).update(data["members"])  # type: ignore[arg-type]
                idx.public_members.setdefault(cls, set()).update(data["public_members"])  # type: ignore[arg-type]
        if want_deprecated:
            for cls, dep in _scan_deprecations(jar, names, chunk_size).items():
                idx.deprecated.setdefault(cls, set()).update(dep)
    return idx


@dataclass
class Symbol:
    owner: str  # dotted FQCN
    member: str  # "name:descriptor"
    sites: Set[str] = field(default_factory=set)  # referencing ext classes

    @property
    def key(self) -> str:
        return f"{self.owner}#{self.member}"


def _ext_classes(classes_dir: str) -> List[str]:
    out: List[str] = []
    for root, _dirs, files in os.walk(classes_dir):
        for f in files:
            if f.endswith(".class"):
                rel = os.path.relpath(os.path.join(root, f), classes_dir)
                out.append(rel[:-6].replace(os.sep, "."))
    return out


def footprint(
    classes_dir: str, api_classes: Set[str], chunk_size: int = 150
) -> Dict[str, Symbol]:
    """QuPath API symbols referenced by the compiled extension in `classes_dir`.

    Only symbols whose owner class is in `api_classes` are kept, which
    auto-excludes the extension's own qupath.ext.* classes and third-party code.
    """
    symbols: Dict[str, Symbol] = {}
    ext = _ext_classes(classes_dir)
    logger.info("footprint: %d compiled classes under %s", len(ext), classes_dir)
    for group in _chunk(ext, chunk_size):
        text = _run(["javap", "-cp", classes_dir, "-c", "-p", *group])
        cur_site = ""
        for raw in text.splitlines():
            s = raw.strip()
            m = re.match(r"(?:class|interface)\s+([\w.$]+)", s)
            if m and s.endswith("{"):
                cur_site = m.group(1)
                continue
            rm = _REF_RE.search(raw)
            if not rm:
                continue
            ref = rm.group(
                1
            )  # e.g. qupath/lib/.../Class.name:desc  OR  qupath/.../Class (class ref)
            if "." in ref and ":" in ref:
                owner_slash, member = ref.rsplit(".", 1)
                owner = owner_slash.replace("/", ".")
            else:
                continue  # bare class ref -- covered when a member of it is used
            if owner not in api_classes:
                continue
            sym = symbols.get(f"{owner}#{member}")
            if sym is None:
                sym = Symbol(owner=owner, member=member)
                symbols[sym.key] = sym
            if cur_site:
                sym.sites.add(cur_site)
    return symbols


# ---------------------------------------------------------------------------
# Static call graph (for seam-test coverage)
# ---------------------------------------------------------------------------

_INVOKE_RE = re.compile(r"//\s+(?:Method|InterfaceMethod|Field)\s+(\S+)")
_BYTECODE_RE = re.compile(r"^\d+:")


@dataclass
class Node:
    key: str  # "owner#name:desc" (owner dotted)
    cls: str
    is_test: bool
    api: Set[str] = field(
        default_factory=set
    )  # QuPath API symbols ("owner#member") called here
    internal: Set[str] = field(
        default_factory=set
    )  # callee node keys within the extension


def _parse_invoke(ref: str, cur_class: str):
    """Return (owner_dotted, 'name:desc') for an invoke/field ref, or None."""
    if ":" not in ref:
        return None
    left, desc = ref.split(":", 1)
    if "." in left:
        owner_path, name = left.rsplit(".", 1)
        owner = owner_path.replace("/", ".")
    else:
        owner, name = cur_class, left  # unqualified -> same-class call
    name = name.strip('"')  # bytecode quotes special names: "<init>" -> <init>
    return owner, f"{name}:{desc}"


def build_callgraph(
    dirs: List[str], api_classes: Set[str], chunk_size: int = 120
) -> Dict[str, Node]:
    """Build a static call graph over the extension classes in `dirs`.

    dirs is [main_classes] or [main_classes, test_classes]; classes found in any
    dir after the first are marked is_test. Edges to classes within the extension
    (any dir) are `internal`; edges whose owner is a QuPath API class are recorded
    as `api` symbols. `invokedynamic` lambda bodies (synthetic `lambda$m$N`) are
    linked back to their enclosing method so coverage flows through lambdas.
    """
    test_classes: Set[str] = set()
    per_dir: List[List[str]] = []
    universe: Set[str] = set()
    for i, d in enumerate(dirs):
        names = _ext_classes(d)
        per_dir.append(names)
        universe.update(names)
        if i > 0:
            test_classes.update(names)

    # javap prints modifiers before the keyword ("public final class X {"), so the
    # class-header pattern must allow them -- an anchored (?:class|...) misses every
    # public class and mis-attributes its methods.
    class_hdr = re.compile(
        r"^(?:(?:public|private|protected|final|abstract|static|sealed|non-sealed)\s+)*"
        r"(?:class|interface|enum|record|@interface)\s+([\w.$]+)"
    )
    nodes: Dict[str, Node] = {}
    for d, names in zip(dirs, per_dir):
        for group in _chunk(names, chunk_size):
            text = _run(["javap", "-cp", d, "-c", "-p", "-s", *group])
            cur_class: Optional[str] = None
            cur_simple = ""
            prev_sig_line = ""
            cur_node: Optional[Node] = None
            for raw in text.splitlines():
                s = raw.strip()
                m = class_hdr.match(s)
                if m and s.endswith("{"):
                    cur_class = m.group(1)
                    cur_simple = cur_class.split(".")[-1].split("$")[-1]
                    prev_sig_line = ""
                    cur_node = None
                    continue
                dm = _DESC_RE.match(raw)
                if dm and cur_class is not None:
                    name = _member_name(prev_sig_line, cur_simple, cur_class)
                    if name:
                        key = f"{cur_class}#{name}:{dm.group(1)}"
                        cur_node = nodes.get(key)
                        if cur_node is None:
                            cur_node = Node(
                                key=key,
                                cls=cur_class,
                                is_test=cur_class in test_classes,
                            )
                            nodes[key] = cur_node
                    else:
                        cur_node = None
                    continue
                im = _INVOKE_RE.search(raw)
                if im and cur_node is not None:
                    parsed = _parse_invoke(im.group(1), cur_class)
                    if parsed:
                        owner, member = parsed
                        if owner in api_classes:
                            cur_node.api.add(f"{owner}#{member}")
                        elif owner in universe:
                            cur_node.internal.add(f"{owner}#{member}")
                    continue
                if (
                    s
                    and not _BYTECODE_RE.match(s)
                    and not s.startswith(
                        (
                            "descriptor:",
                            "flags:",
                            "Code:",
                            "//",
                            "#",
                            "stack=",
                            "Constant",
                            "Runtime",
                            "Signature:",
                            "Exceptions:",
                            "line ",
                            "LineNumber",
                            "Local",
                            "StackMap",
                            "BootstrapMethods",
                            "InnerClasses",
                            "default_",
                        )
                    )
                ):
                    prev_sig_line = s

    _link_lambdas(nodes)
    return nodes


def _link_lambdas(nodes: Dict[str, Node]) -> None:
    """Add internal edges from an enclosing method to its lambda synthetics so
    coverage flows into `lambda$m$N` bodies (reached via invokedynamic, which the
    bytecode-comment scan does not link)."""
    by_class: Dict[str, List[str]] = {}
    for key, n in nodes.items():
        by_class.setdefault(n.cls, []).append(key)
    for key, n in nodes.items():
        name = key.split("#", 1)[1].split(":", 1)[0]
        if not name.startswith("lambda$"):
            continue
        parts = name.split("$")
        if len(parts) < 3:
            continue
        enclosing = parts[1]
        for other in by_class.get(n.cls, []):
            oname = other.split("#", 1)[1].split(":", 1)[0]
            if oname == enclosing:
                nodes[other].internal.add(key)
