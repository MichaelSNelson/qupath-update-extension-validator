# Agent migration prompt (template)

Copy this into your coding agent (e.g. Claude Code) from **inside the extension
repo you are upgrading**, after running:

```bash
python3 -m scout --config config.yaml --repo <REPO> --deprecations --seam --migrate
```

Then paste the prompt below, filling in `<REPO>` and the path to the generated
`<REPO>.MIGRATION.md`. The agent does the mechanical edits; **you** own the gates.

---

You are upgrading the QuPath extension in this repo to a new QuPath version. A
static analysis (`qupath-update-extension-validator`) has produced a migration
runbook at `<PATH>/<REPO>.MIGRATION.md` and a machine-readable
`<PATH>/<REPO>.tasks.json`. Work strictly within these rules:

1. **Read `<REPO>.tasks.json`.** Do the `broken` tasks first, then `deprecated`.
   Do not invent work outside the task list.
2. **For each `broken` task:** open each call site listed, and change the call to
   the suggested replacement if one is given. If the suggestion is "check release
   notes," STOP and ask me — do not guess an API that may not exist (no
   hallucinated methods, no casting to silence the type error, no deleting the
   call).
3. **After each task, compile** (`./gradlew compileJava`) and fix only genuine
   fallout from that change. Never edit tests to make them pass; if a test fails,
   surface it.
4. **When all `broken` tasks are done,** tell me. I will re-run the validator; the
   repo's BROKEN count must be zero before we continue to deprecations.
5. **For `deprecated` tasks,** migrate to the replacement named in the API's
   javadoc `@deprecated`. If there is no drop-in replacement, leave the call and
   note it — do not force a risky change.
6. **Seam warning:** the runbook lists QuPath API this repo depends on that **no
   test reaches**. If a fix touches one of those seams, say so explicitly in your
   summary so I can add a characterization test — a green compile there is not
   evidence the behaviour is preserved.
7. **Output:** a short summary of what changed, per task, with the files touched,
   and an explicit list of anything you skipped or flagged.

Do not push, do not commit, do not change version numbers or CI config. Leave all
edits unstaged for my review.
