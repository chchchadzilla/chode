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

- 🏁 **`chode race "<task>"`** gives one task to several brains: your Claude, ChatGPT or Gemini subscription, an API key, a local model. `--with claude,codex` picks them, `--check "pytest -q"` runs your tests in every runner's copy. It uses the brain you are on, then the others you set up, and a runner never switches brains.
- 🧳 **`chode side "<task>"`** sends one runner off in the background while you keep working. **`chode runs`** shows them all: keep, undo, diff, tell, stop, drop.
- 🧱 **A private copy per runner.** Made from a snapshot of the folder as it is, uncommitted files included, without touching your index, branches or stash. Each copy is its own repository: its stash and branches are its own and it has nowhere to push. A plain folder works too and gets no `.git`.
- ↩️ **Keep is all or nothing and can be undone.** If you edited the same lines in the meantime, nothing is written. Dropped work is parked for 14 days before it is deleted.
- 🚦 **Six words, always exact:** Needs you, Working, Done, Failed, Stopped, Stale. No hidden runners: leaving with runners still working asks what to do with them.
- 🖥️ **The Deck** is now the wall of runners: Allow and Deny on the card, a runner's changes as a diff you can leave notes on (each note goes back with the code it points at), stop, history search, a phone layout. One page, nothing loaded from the internet.
- 🔒 **`chode privacy`** lists every address CHODE can contact with your settings. **`chode uninstall`** removes it and asks before touching your data.

## Less friction

- 🪟 **Windows is one paste.** The installer gets Python when there is none, and leaves a CHODE icon on the Desktop and in the Start menu.
- 🐧 **`install.sh` no longer needs git**, and handles a locked system Python (Debian, Ubuntu, Homebrew) by itself.
- 🌐 **A new landing page** (`site/index.html`): one request, 23 KB, a real transcript, what each brain costs.

## Fixed before it shipped

Reviewers were set on this version with one job: break it. The first round found 30 problems, each with a script that reproduces it; a second round, set on the fixes, found 12 more. All 42 are fixed, none of the scripts reproduces any longer, and 54 new tests hold the fixes in place. The ones that mattered most:

- A runner's work could be read as "no changes" and cleared away: when `.chode/` was in `.gitignore`, and when the work was in files your ignore rules hide (an edited `.env`). Now a copy that holds any work, or that can't be read or parked, is never removed.
- `git diff --output=<file>` and `git log --output=<file>` were on the list of commands that never ask, so a model could write any file unasked, and from there make git run a program. They ask now, in any disguise (quotes, `${IFS}`, `> $null"file"`), and CHODE no longer trusts anything a runner writes into its own copy's `.git`.
- Keeping a runner that had turned a folder into a file (or the reverse) put files in the wrong place, and undo did not restore it. Keep and undo are now exact for those, for symlinks and for odd file names, and a keep cut off half-way can be undone.
- Resuming a past session wrote it over the session you had just left. Both are kept now.
- The Deck's bare address redirected to the keyed link, so any program on the computer could get the key. It no longer does, and requests from other sites are refused.
- **Stop** in the Deck waited for the model's first word (seven seconds, measured). It takes about half a second now.
- A runner whose brain failed could fall back to the free community model. A runner is one brain now.

## Honest notes

- Not tested on a real Windows machine: the new installer steps (winget, python.org, shortcuts), Windows PowerShell 5.1 itself, and what happens to runners when the terminal closes.
- Races were run for real on a Claude subscription only, not yet on Codex or Gemini.
- Still Orca's and not CHODE's: a phone app, bots that react to Slack, GitHub and Linear, a built-in browser, operating other apps.

243 offline tests. Full details in [CHANGELOG.md](https://github.com/chchchadzilla/chode/blob/main/CHANGELOG.md). Wheels and sdists are attached below.
