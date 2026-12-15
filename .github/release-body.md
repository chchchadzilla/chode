![CHODE: code thicc like a tuna can. New in v2.0.2](https://raw.githubusercontent.com/chchchadzilla/chode/main/assets/chodebanner.png)

**CHODE 2.0.2** 🥫

> A small release on top of 2.0.1 "Race": one bug fixed, and a new mark.

## Install / update

```bash
irm https://raw.githubusercontent.com/chchchadzilla/chode/main/install.ps1 | iex         # windows (gets Python for you if it is missing)
curl -fsSL https://raw.githubusercontent.com/chchchadzilla/chode/main/install.sh | sh   # mac / linux
pipx install git+https://github.com/chchchadzilla/chode                                 # anywhere (or the wheel below)
```
Running from a checkout? `git pull`, then `.\chode-start` (Windows) or `./chode-start`.

## Fixed

- 🛑 **`chode race --help` started a race.** The word `--help` was taken as the task, so the project was copied, sent to the brains and the quota was spent on a task nobody meant. `chode side --help` did the same with one runner. `--help` and `-h` now print the options for `race`, `side` and `runs`, and start nothing.
- ✋ **A mistyped option is refused.** `chode race --chekc "pytest -q" fix it` used to race on a task that began with `--chekc`. Now it lists the options and starts nothing; so does an option missing its value (`-n`). The same holds for `/race` and `/side` in a session and for the Deck's box. A quoted task that opens with a dash (`chode race "--help flag is broken, fix it"`) is still a task.

## Changed

- 🎨 **A new look.** CHODE has a mascot. The banner above opens the README and the landing page. The icon cut from it sits next to the name in the Deck and on the landing page, is the tab icon of both, and is the picture on the Windows shortcut the installer makes. Both pages still load nothing from anywhere: the pictures are carried inside the page.

## Everything from 2.0.1 is still here

`chode race`, `chode side`, `chode runs`, the Deck as a wall of runners, the one-paste Windows install, `chode privacy` and `chode uninstall`: see the [2.0.1 notes](https://github.com/chchchadzilla/chode/releases/tag/v2.0.1).

## Honest notes

- The fix was found by running the published 2.0.1, not by its tests. A test now holds it in the terminal, in a session and in the Deck.
- Still not tested on a real Windows machine: the installer steps (winget, python.org, shortcuts and the new shortcut picture), Windows PowerShell 5.1 itself, and what happens to runners when the terminal closes.
- Races were run for real on a Claude subscription only, not yet on Codex or Gemini.

245 offline tests. Full details in [CHANGELOG.md](https://github.com/chchchadzilla/chode/blob/main/CHANGELOG.md). Wheels and sdists are attached below.
