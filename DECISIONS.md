# DECISIONS

Every project decision, by area, oldest first within each area. Each entry gives the date, the decision,
the reason when known, options turned down when known, and the PR. Status tags: **[DEV]** decided by the
developer; **[DEV + GUESS]** decided, with parts marked [GUESS] still to confirm; **[GUESS]** not confirmed.


## Open guesses

None yet

## Build (make-stick)

- **[DEV]** 2026-12-15: hints that tell you to run a command again give the whole command, ready to copy and
  paste (`python3 <repo>/content/stage.py --root <build folder> download --profile <profile>`, same for
  `guide`). Reason: DEV could not paste "run `download` again, or `guide --profile usb512`" after the usb512
  `--container` run failed. PR: this thread's PR (fix Khan Academy download in `--container`).
