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

## Install / requirements

- A JDK (uses `javap`, `jar`). Java 17+ recommended.
- Python 3.8+ with PyYAML (`pip install --user pyyaml`).

No build step; run it from a checkout.

## Usage

```bash
python3 -m scout --config config.yaml            # scan all repos in the config
python3 -m scout --config config.yaml --repo qupath-extension-qpsc   # just one
python3 -m scout --config config.yaml --deprecations                 # add the (slower) deprecation scan
```

Reports land in the configured `output/` dir: one `<repo>.md` each, a `SUMMARY.md`
roll-up table, and a machine-readable `summary.json` for CI or an agent.

Each target repo must be **compiled** first (the footprint is read from
`build/classes/java/main`): run its `./gradlew compileJava` before scanning.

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

## The honest limitation

Static API diff catches **signatures, not semantics**. A method that keeps the same
signature but changes behaviour (a coordinate convention flips, a default changes) is
invisible here and will break quietly. The only defence is **characterization tests
pinned to the QuPath boundary**. Treat a clean scout report as "it will compile," not
"it will behave" -- the residual risk lives in your test coverage at the API seam.

## Status

v1: footprint, API index + diff, intersection reports, deprecation scan, toolchain
preflight, config-driven multi-repo runs, unit-tested intersection logic. See
`tests/`. Roadmap (japicmp/revapi swap-in, an agent-driven migration workflow with
review gates, a seam-test-coverage report) is in the design doc that ships with this
tool's home project.

## License

MIT -- see [LICENSE](LICENSE).
