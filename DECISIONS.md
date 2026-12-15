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
- **[DEV]** 2026-12-15: approved making `make-stick.py --container` (rootless) the default and removing the sudo
  ticket keeper, once DEV's real-stick `--container` test passes (`--practice --container` already passed).
  PR: this thread's second PR.


## Working method

- **[DEV]** 2026-12-15: TODO.md lists DEV's hand tests by where they run: on the workstation, on a laptop booted
  from the stick, and on other computers and phones (stick not booted). Every test run from a command line
  gives the exact command to copy, and a long test is split into numbered steps that say what to write down,
  because each step runs long and DEV walks away. Reason: makes a testing sitting efficient and easy to pick up
  again. PR #4.
- **[DEV]** 2026-12-15: DEV's usual build loop is a `make-stick.py --practice` image first, changes tried on it,
  and a real stick only for the final good run. A TODO idea asks to write the practice image itself to the
  stick. PR #4.

## Phase 3 (WiFi hotspot)

- **[DEV]** 2026-12-15: the hotspot's WiFi name stays `Emergency-Info` (`HOTSPOT_SSID`). It worked on DEV's
  phones and laptops, including the other kind of phone and more laptops. PR #4.
