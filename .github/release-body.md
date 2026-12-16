**CHODE 2.0.4** 🥫

> A fix release for Windows: the Deck's link could open `{"error": "not found"}`, and Race could not start.

## Install / update

```bash
irm https://raw.githubusercontent.com/chchchadzilla/chode/main/install.ps1 | iex         # windows (gets Python for you if it is missing)
curl -fsSL https://raw.githubusercontent.com/chchchadzilla/chode/main/install.sh | sh   # mac / linux
pipx install git+https://github.com/chchchadzilla/chode                                 # anywhere (or the wheel below)
```
Running from a checkout? `git pull`, then `.\chode-start` (Windows) or `./chode-start`.

## Fixed

- 🚪 **On Windows the Deck's link could answer `{"error": "not found"}`.** Reported the day 2.0.3 went out. An older Deck was still running on the same port. On Windows, Python's web server may bind a port another program is listening on, so the new Deck started "successfully" on a port whose visitors went to the old one, which does not know the new link's key. The Deck now asks Windows for its port exclusively, checks after binding that it is the one answering there, and moves to the next port if it is not. When the usual port is busy it says so and names the port it took.
- 🔒 The same change closes a hole: another program on the computer could have bound over a running Deck's port in the same way.
- 🧭 An old Deck link opened in a browser now says in words that it belongs to an earlier Deck and where the new link is.
- 🏁 **Race never worked on Windows.** It stopped with `git checkout failed: error: object directory C:/.../.git/objects? does not exist`. The "?" is a carriage return: CHODE wrote the file that points a runner's copy at your project's history as text, and Windows put `\r\n` where the program wrote `\n`. Every file git reads is now written byte for byte, and so is what git is told on its input.
- 🧾 **Keep said you had edited files you had not touched**, in a project whose files are stored with Windows line endings while git's `core.autocrlf` is on (Git for Windows turns it on). Nobody reported this one: it turned up here when Windows line endings were forced onto every Race test. A file the runner changed came up as "you changed it too", one it removed as a conflict, and undo skipped it. Fixed for keep and undo.

## Everything from 2.0.1 to 2.0.3 is still here

`chode race`, `chode side`, `chode runs`, the Deck as a wall of runners, the Deck that opens at once and answers to **o** and **q**, the one-paste Windows install, the mascot: see the [2.0.3](https://github.com/chchchadzilla/chode/releases/tag/v2.0.3), [2.0.2](https://github.com/chchchadzilla/chode/releases/tag/v2.0.2) and [2.0.1](https://github.com/chchchadzilla/chode/releases/tag/v2.0.1) notes.

## Honest notes

- The first two were found by a person using 2.0.3 on Windows, not by its tests. Each was reproduced here by making this machine behave the way Windows does (a taken port that binds anyway; text files that get `\r\n`), the reported error appeared, and tests now hold both. The whole test suite was then run with Windows line endings forced on, which is how the third was found. Nothing here has been run on a real Windows machine, so a race on Windows may still have something further down the road that these tests cannot see.
- If an older Deck is still open it keeps its port and its own link; the new Deck takes the next port. Closing the old window frees the port.
- Started from `chode-start.bat`, Ctrl-C makes Windows ask "Terminate batch job (Y/N)?" after the Deck closes. That is Windows; **q** avoids it.
- Races were run for real on a Claude subscription only, not yet on Codex or Gemini.

268 offline tests. Full details in [CHANGELOG.md](https://github.com/chchchadzilla/chode/blob/main/CHANGELOG.md). Wheels and sdists are attached below.
