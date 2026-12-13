**CHODE 2.0.1: Race.** 🥫

> One task, several brains at once, each in its own private copy of your project. You see who needs you, what each one changed and whether your check passed. You keep the best. Keep can be undone.

## Install / update

```bash
irm https://raw.githubusercontent.com/chchchadzilla/chode/main/install.ps1 | iex         # windows (gets Python for you if it is missing)
curl -fsSL https://raw.githubusercontent.com/chchchadzilla/chode/main/install.sh | sh   # mac / linux
pipx install git+https://github.com/chchchadzilla/chode                                 # anywhere (or the wheel below)
```
Running from a checkout? `git pull`, then `.\chode-start` (Windows) or `./chode-start`.

## New

- 🏁 **`chode race "<task>"`** gives one task to several brains: your Claude, ChatGPT or Gemini subscription, an API key, a local model. `--with claude,codex` picks them, `--check "pytest -q"` runs your tests in every runner's copy. It never uses a brain you didn't set up.
- 🧳 **`chode side "<task>"`** sends one runner off in the background while you keep working. **`chode runs`** shows them all: keep, undo, diff, tell, stop, drop.
- 🧱 **A private copy per runner.** Made from a snapshot of the folder as it is, uncommitted files included, without touching your index, branches or stash. Each copy is its own repository: its stash and branches are its own and it has nowhere to push. A plain folder works too and gets no `.git`.
- ↩️ **Keep is all or nothing and can be undone.** If you edited the same lines in the meantime, nothing is written. Dropped work is parked as a patch for 14 days.
- 🚦 **Six words, always exact:** Needs you, Working, Done, Failed, Stopped, Stale. No hidden runners: leaving with runners still working asks what to do with them.
- 🖥️ **The Deck** is now the wall of runners: Allow and Deny on the card, a runner's changes as a diff you can leave notes on (each note goes back with the code it points at), stop, history search, a phone layout. One page, nothing loaded from the internet.
- 🔒 **`chode privacy`** lists every address CHODE can contact with your settings. **`chode uninstall`** removes it and asks before touching your data.

## Less friction

- 🪟 **Windows is one paste.** The installer gets Python when there is none, and leaves a CHODE icon on the Desktop and in the Start menu.
- 🐧 **`install.sh` no longer needs git**, and handles a locked system Python (Debian, Ubuntu, Homebrew) by itself.
- 🌐 **A new landing page** (`site/index.html`): one request, 23 KB, a real transcript, what each brain costs.

## Fixed before it shipped

- A runner's work could be read as "no changes" and cleared away when `.chode/` was in `.gitignore`. Found by racing two runners on a real subscription; fixed, and a copy whose changes can't be saved is never removed.

## Honest notes

- Not tested on a real Windows machine: the new installer steps (winget, python.org, shortcuts) and what happens to runners when the terminal closes.
- Races were run for real on a Claude subscription only, not yet on Codex or Gemini.

188 offline tests. Full details in [CHANGELOG.md](https://github.com/chchchadzilla/chode/blob/main/CHANGELOG.md). Wheels and sdists are attached below.
