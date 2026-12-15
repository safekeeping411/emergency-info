---
description: Refresh the CLAUDE.md snapshot and TODO.md from measured state, then commit and push, so the next session starts cold without re-deriving anything.
argument-hint: "[optional note about what to emphasise, e.g. 'Phase 2 script half done']"
allowed-tools: Bash(git:*), Bash(python3:*), Bash(bash tests/*), Bash(shellcheck:*), Bash(gh api:*), Bash(rm -rf tests/__pycache__ __pycache__), Bash(ls:*), Bash(grep:*), Bash(wc:*), Read, Edit, Write
---

Close out this session by bringing the snapshot in `CLAUDE.md` and the checklist in
`TODO.md` in line with reality, so the next session (likely a fresh Claude Code web
session with no memory of this one) can start work at once.

Emphasis for this handoff, if any: $ARGUMENTS

## State already gathered

- Branch: !`git rev-parse --abbrev-ref HEAD`
- Last commit: !`git log --oneline -1`
- Uncommitted files: !`git status --short | wc -l`
- Ahead of claude-project: !`git rev-list --count origin/claude-project..HEAD 2>/dev/null || echo "?"` · Behind: !`git rev-list --count HEAD..origin/claude-project 2>/dev/null || echo "?"`
- Open TODO.md items: !`grep -c '^- \[ \]' TODO.md`
- Interpreter: !`python3 --version` (venv: !`test -x venv/bin/python && venv/bin/python --version || echo none`)

## What to do

**1. Measure, never recall.** Run the checks from the *Checks* section of `CLAUDE.md`
(the same as CI job `checks`). They take about a minute and are all offline:

```
rm -rf tests/__pycache__ __pycache__
. venv/bin/activate   # python3 -m venv venv && venv/bin/pip install -r requirements.txt, if missing
shellcheck --severity=warning usb/*.sh tests/*.sh
bash tests/test_make_usb.sh
python3 .github/scripts/check_md_links.py
python3 .github/scripts/check_data_files.py
python3 -m unittest discover -s tests -v
python3 content/totals.py
```

The `make-usb.sh` loop-device tests need `sudo` plus `gdisk` and `exfatprogs`; without
them they are skipped, so say "skipped" rather than "passed" (CI runs them). Never run
`usb/make-usb.sh` against a real disk and never download real content. Use the real
pass / fail / skip counts each command prints. If anything is **not** green, do not
write a green baseline: name what failed, say so in the snapshot, and say in your reply
that the tree is left red and why. A handoff that overstates health is worse than none.
If the user says the checks just ran, a "last full run" line with its commit is
acceptable instead; say that you did not re-run them.

**2. Rewrite the snapshot block in `CLAUDE.md`, in place.** It sits at the top of the
section `## Current plan and next actions`, between `<!-- handoff:start -->` and
`<!-- handoff:end -->`. Replace the whole body of the block; never append a block per
session. Also set the section heading to `## Current plan and next actions (YYYY-MM-DD,
at <short hash of HEAD before this handoff commit>)`. When a claim elsewhere in
`CLAUDE.md` turned out wrong, replace it with the corrected one (a clause plus the
commit hash), as *Keeping this file accurate* says. Keep the block to about 60 lines,
with these parts:

- **Where things stand**: branch, HEAD, ahead/behind claude-project, whether a PR exists
  for the branch and whether it is open, merged or closed (read it with
  `gh api "repos/safekeeping411/emergency-info/pulls?state=all&head=safekeeping411:<branch>"`,
  read-only), the measured check results, the interpreter.
- **Done this session**: one line per finished item, with its commit or PR and the test
  that guards it (`tests/test_stage.py::StageTest::test_name` or the name printed by
  `tests/test_make_usb.sh`), so a later change that breaks it knows which contract it
  violated.
- **Needs a human to try it**: short. For each item: what to try (for example run
  `make-usb.sh` on a real stick, open the drive on a Mac), the exact command or place,
  and what to report back. This list lives nowhere else, so do not drop an item
  The-Developer has not yet confirmed.
- **Next, in order**: the remaining work as a sequence with the ordering rationale.
  Flag what needs a whole session, what waits on The-Developer, and anything that
  changes what lands on the drive (manifest items, folder layout, drive label).
- **Stale baselines**: numbers this session's changes moved, such as the profile totals
  table in `content/README.md` (re-run `python3 content/totals.py`) or manifest sizes
  still marked `size_guess`. Write "none" if none.
- **Traps this session actually hit**: only real ones that cost time. Highest-value part
  for a cold session.

**3. Edit `TODO.md`.** It lists open items only (`- [ ]`). Delete items that are done
(git history and DECISIONS.md are the record); if part of one is still open for
The-Developer, replace it with a new item for that part. Add newly found work at the
bottom of its group, one line each, with its evidence (file:line, measured numbers,
repro). Do not reword The-Developer's own items except to delete them when done.

**4. Verify the doc against the code.** Every path, test name, flag and hash the block
cites must resolve: `git cat-file -e <hash>`, `grep -n` for the symbol, and
`python3 -m unittest -v <module.Class.test>` (or `grep` in `tests/test_make_usb.sh`)
for a test. Fix or drop what does not. Take counts from the run in step 1; never carry
a number forward by hand.

**5. Commit and push** on the current thread branch (`git push -u origin <branch>`).
End the commit message with the attribution lines from the session's system reminder,
if there is one. Follow the branch workflow in `CLAUDE.md`: PRs go into
`claude-project`, only when The-Developer asked for one, and The-Developer merges. If a
PR for the branch is already merged, say so and say that the branch needs restarting
from the latest `claude-project` before more work; do not push new commits on top of
the merged history.

## Rules for this repo

- Never commit downloaded content, staging folders, ZIMs, map extracts or secrets.
- No model identifier in the commit message or in the files.
- Keep the tone of the file: specific, evidence first, no filler. Unknown is written as
  unknown, or marked **[GUESS]**.
- One snapshot only: do not create a second handoff section anywhere.

Finish by telling The-Developer, in a few lines, what changed in `CLAUDE.md` and
`TODO.md`, the measured check results, and the first action of the next session.
