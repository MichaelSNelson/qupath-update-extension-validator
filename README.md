# qupath-update-extension-validator

_(CLI module: `scout` -- run as `python3 -m scout`.)_

Point it at a set of QuPath extension repos and two QuPath versions; get a
per-repo, evidence-backed worklist for the upgrade: what **broke**, what got
**deprecated**, and what **new API** you could adopt -- plus a build-toolchain
**preflight**.

It exists for the unglamorous reality that a lab accumulates many QuPath
extensions, and when a new QuPath minor version lands (0.7 -> 0.8), *someone* --
often not the person who wrote them -- has to make them all work again. This
turns that blank-page question into a ranked, call-site-level checklist.

## The idea

Don't read QuPath's whole changelog. Compute an intersection:

> **(the exact QuPath API symbols each repo calls)** INTERSECT **(what changed
> between the old and new QuPath)**

Everything outside that intersection is noise. What's left is the actual work.

Both inputs come from the JDK's own `javap`, so the only dependency is a JDK on
the PATH (plus PyYAML for the config). No japicmp/revapi jar to vendor, no network.

## What it reports, per repo

| Bucket | Meaning |
|---|---|
| **BROKEN** | API you call that was removed or had its signature changed -- must fix, with call sites |
| **DEPRECATED** | API you call that is newly `@Deprecated` -- migrate (opt-in `--deprecations` scan) |
| **OPPORTUNITY** | new public members added on classes you already use -- the `GeneralTools`-first policy, automated |
| **Preflight** | Java-toolchain mismatches in `build.gradle.kts` / CI workflows vs the target version's required JDK |
| **Seam coverage** | (opt-in `--seam`) what fraction of your QuPath API footprint is reachable from a test -- the residual behavioural-risk metric, with the uncovered seams ranked by call sites |

## Seam-test coverage -- the residual-risk number

Static API diff catches signatures, not semantics. A QuPath method that keeps its
signature but changes behaviour breaks you silently, and the only defence is a test
that exercises that seam. `--seam` quantifies your exposure:

> seam coverage = (QuPath API symbols your production code calls that are reachable
> from a test method) / (all QuPath API symbols your production code calls)

It builds a static call graph from the compiled `main` + `test` classes (`javap -c`),
BFS's from the test methods, and reports the covered fraction plus the **uncovered
seams ranked by how many call sites depend on them**. A low number is a reliable
alarm; a high number is "probably", not a proof (virtual dispatch is resolved to the
static type; reflection edges are invisible). This is the metric that makes the
"it compiles" vs "it behaves" gap measurable.

## Agent-driven migration

`--migrate` writes, per repo, a `<repo>.MIGRATION.md` runbook (ordered tasks with
call sites, suggested replacements from a same-name-overload heuristic, and explicit
human review gates) plus a machine-readable `<repo>.tasks.json`. Hand these to a
coding agent using the ready-made [`AGENT_PROMPT.md`](AGENT_PROMPT.md) template: the
agent does the mechanical edits, you own the gates (review the diff, run tests,
re-run the validator until BROKEN hits zero, smoke-test). The tool never rewrites
code or pushes anything itself.

## Install / requirements

- A JDK (uses `javap`, `jar`). Java 17+ recommended.
- Python 3.8+ with PyYAML (`pip install --user pyyaml`).

No build step; run it from a checkout.

## Usage

```bash
python3 -m scout --config config.yaml            # scan all repos in the config
python3 -m scout --config config.yaml --repo qupath-extension-qpsc   # just one
python3 -m scout --config config.yaml --deprecations                 # add the (slower) deprecation scan
python3 -m scout --config config.yaml --seam                         # add seam-test coverage
python3 -m scout --config config.yaml --seam --migrate               # + agent-ready migration runbooks
```

Reports land in the configured `output/` dir: one `<repo>.md` each, a `SUMMARY.md`
roll-up table, and a machine-readable `summary.json` for CI or an agent.

Each target repo must be **compiled** first (the footprint is read from
`build/classes/java/main`): run its `./gradlew compileJava` before scanning.

## Getting the QuPath jars

QuPath publishes to the **SciJava** Maven repo (not Maven Central). If the version
you want isn't already in your Gradle cache, fetch the library jars directly:

```bash
scripts/fetch-qupath-jars.sh 0.8.0 ./qupath-jars/0.8.0
```

then point the config's `paths:` at those jars. Relative `paths:`, repo `path:` and
`output:` values all resolve against the folder the config file is in, so a config in
`configs/` uses `../qupath-jars/0.8.0/*.jar`. A ready sweep config
for all the local extension repos is in
[`configs/qupath-0.7-to-0.8.example.yaml`](configs/qupath-0.7-to-0.8.example.yaml).

## Config

See [`config.example.yaml`](config.example.yaml). Minimal shape:

```yaml
old:                         # baseline QuPath version
  label: "0.7.0"
  coordinates:               # resolved from the Gradle cache; or use `paths:` globs
    - io.github.qupath:qupath-core:0.7.0
    - io.github.qupath:qupath-gui-fx:0.7.0
new:
  label: "0.8.0"
  coordinates:
    - io.github.qupath:qupath-core:0.8.0
    - io.github.qupath:qupath-gui-fx:0.8.0
packages: ["qupath."]        # owner prefixes that count as "QuPath API"
required_jdk: 21             # target version's toolchain; preflight compares
output: ./reports
repos:
  - name: my-extension
    path: ../my-extension    # relative to this config file
    classes: build/classes/java/main
```

Add as many `repos:` as you like -- that is the "point it at N repos and run" property.

## How it works

1. **API index** -- `javap -p -s` over every class in the QuPath library jars of each
   version, keyed `name:descriptor`. `javap -v` adds a best-effort deprecation flag.
2. **Footprint** -- `javap -c -p` over each repo's compiled classes; keep referenced
   symbols whose owner is a QuPath API class (auto-excludes your own `qupath.ext.*`
   and third-party code).
3. **Diff + intersect** -- removed/added/deprecated members; cross with each footprint.
4. **Preflight** -- grep build files + CI workflows for a JDK below the target's requirement.
5. **Seam coverage** (`--seam`) -- static call graph over `main` + `test` classes; BFS from
   test methods; a production QuPath call is covered if a reachable production method makes it.
6. **Migration** (`--migrate`) -- render the impact into an agent-consumable runbook + tasks.

## The honest limitation

Static API diff catches **signatures, not semantics**. A method that keeps the same
signature but changes behaviour (a coordinate convention flips, a default changes) is
invisible here and will break quietly. The only defence is **characterization tests
pinned to the QuPath boundary**. Treat a clean scout report as "it will compile," not
"it will behave" -- the residual risk lives in your test coverage at the API seam.

A real case: QuPath 0.7.1, a patch release, changed no signatures (scout reported zero
BROKEN and zero DEPRECATED across 22 repos), yet every built-in `readRegion` started throwing
`IOException` for requests that overhang the image, where 0.7.0 had padded them with zeros,
and the deprecated `readBufferedImage` started throwing `UnsupportedOperationException`. For
a patch release, read the QuPath source diff of the methods in your footprint as well
(`git diff v0.7.0 v0.7.1 -- '*.java'` in a QuPath clone was 38 files).

Patch releases also add API. Anything in OPPORTUNITY that is new in the patch cannot be
used while your extensions still support the older version: the call fails with
`NoSuchMethodError` on it.

There is a second blind spot worth naming, because it looks like nothing until it costs
you an afternoon. Some QuPath methods are **not deprecated**, keep their signature
forever, and behave correctly -- but log a warning telling you to call something else,
based on the **argument value** at runtime:

```java
det.setPathClass(PathClass.getNullClass());
// WARN  Please use PathObject.resetPathClass() instead of setting to
//       PathClassFactory.NULL_CLASS
```

There is no bytecode signal here, so scout cannot see it by construction: nothing was
removed, nothing was deprecated, no signature moved. It is invisible until an extension
does it inside a per-object loop, at which point one warning becomes one warning *per
detection* -- 67,228 identical lines on one 304k-cell run in our own code, burying every
message that mattered. Finding this class needs a different input entirely (QuPath's
source, and its `logger.warn` strings), and the fix pattern is to normalise the argument
once at a choke point rather than trust every call site.

## Status

Implemented: footprint, API index + diff, intersection reports (BROKEN / DEPRECATED /
OPPORTUNITY), deprecation scan, toolchain preflight, **seam-test coverage** (`--seam`),
**agent-driven migration runbooks** (`--migrate` + `AGENT_PROMPT.md`), config-driven
multi-repo runs, and unit-tested intersection + seam + migration logic (see `tests/`).

Roadmap: japicmp/revapi swap-in for binary-vs-source nuance; a transitive
seam-coverage mode that follows interface/override edges; CI integration
(fail on new BROKEN).

## License

MIT -- see [LICENSE](LICENSE).
