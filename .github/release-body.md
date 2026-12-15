**CHODE 2.0.3** 🥫

> A fix release: opening the Deck could look like a frozen terminal.

## Install / update

```bash
irm https://raw.githubusercontent.com/chchchadzilla/chode/main/install.ps1 | iex         # windows (gets Python for you if it is missing)
curl -fsSL https://raw.githubusercontent.com/chchchadzilla/chode/main/install.sh | sh   # mac / linux
pipx install git+https://github.com/chchchadzilla/chode                                 # anywhere (or the wheel below)
```
Running from a checkout? `git pull`, then `.\chode-start` (Windows) or `./chode-start`.

## Fixed

- 🧊 **Opening the Deck could look like a frozen terminal.** Reported from Windows PowerShell the day 2.0.2 went out. `chode gui` did all of its start-up work before it printed a word, on a screen the menu had just cleared, and on Windows the waits in that work swallow Ctrl-C until they end. Once it was up, it printed one line and ignored the keyboard. Now the link is on screen and the browser opens at once, and start-up runs behind the page. The window says in plain words that it is the Deck's engine and is not frozen, and it answers: **o** opens the page again, **q** stops the Deck.
- 🐘 **Starting CHODE in a big folder that is not a project took minutes.** The automatic backup visited every file before it looked at its size limit: 76 seconds of silence in a test folder of 300,000 files. It now stops the moment a limit is passed, never runs in your home folder or at the top of a drive, and no longer holds the session up while it works.
- ⏳ **Slow MCP servers were waited for one after another**, 30 seconds each. They now share one 30 seconds, and a late one joins when it is ready.
- 📏 **Three rows of the main menu sat one column to the left** (*Open the Deck*, *Tuning*, *Health check*). Their icons were narrower than the rest. All twelve are the same width now.
- A Deck that found no free port, opened with `/gui` from a chat, now hands the chat back.

## Everything from 2.0.1 and 2.0.2 is still here

`chode race`, `chode side`, `chode runs`, the Deck as a wall of runners, the one-paste Windows install, the mascot: see the [2.0.2 notes](https://github.com/chchchadzilla/chode/releases/tag/v2.0.2) and the [2.0.1 notes](https://github.com/chchchadzilla/chode/releases/tag/v2.0.1).

## Honest notes

- This was found by a person using 2.0.2 on Windows, not by its tests. The cause could not be watched on their machine, so every way the Deck's start could hold the terminal was fixed, not one. Tests now hold each of them, including the Deck run in a real terminal and stopped with q and with Ctrl-C.
- Still not run on a real Windows machine: the key reading there is tested against a stand-in for the Windows keyboard, and the installer steps, the shortcut picture and Windows PowerShell 5.1 are untested as before.
- Started from `chode-start.bat`, Ctrl-C makes Windows ask "Terminate batch job (Y/N)?" after the Deck closes. That is Windows; **q** avoids it.
- Races were run for real on a Claude subscription only, not yet on Codex or Gemini.

256 offline tests. Full details in [CHANGELOG.md](https://github.com/chchchadzilla/chode/blob/main/CHANGELOG.md). Wheels and sdists are attached below.
