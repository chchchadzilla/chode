**CHODE 2.0.0 — thiccer, shorter, more tuna cans.** 🥫

> The Plan Bridge was rebuilt after "it's giving errors when trying to ride claude", and checked against the real, current `claude`, `codex` and `gemini` CLIs. Your subscription now drives CHODE's tools **from any folder**, with CHODE's own permission prompts and `/undo`.

## Install / update

```bash
curl -fsSL https://raw.githubusercontent.com/chchchadzilla/chode/main/install.sh | sh   # mac / linux
irm https://raw.githubusercontent.com/chchchadzilla/chode/main/install.ps1 | iex         # windows
pipx install git+https://github.com/chchchadzilla/chode                                 # anywhere (or the wheel below)
```
Running from a checkout? `git pull`, then `.\chode-start` (Windows) or `./chode-start`.

## Thiccer

- 🔧 **`ride` and plan providers work from any folder.** They only worked when you were standing in the CHODE checkout ("No module named chode" everywhere else).
- 🔗 **The link.** A plan model's tool calls run in the CHODE session you're looking at: CHODE's own permission prompt with the diff, `/undo`, skills, todos, your MCP servers, the ledger. Same as an API key.
- 📥 **Prompt on stdin.** Nothing you type meets a shell, a quoting rule or Windows' 32,767-character limit.
- 🧭 **Current CLIs.** Codex dropped `--full-auto`; Gemini only takes MCP servers from settings files. Both fixed.
- 🚫 **Errors are errors.** A usage limit, unknown model or signed-out CLI is never shown as the model's answer.
- 🔒 **`ride codex|gemini` no longer writes your private notes into the project.**
- 🩺 **`chode doctor` proves the chain:** CLI found → runs → signed in → tool server starts.
- 💾 **Config saves only what you changed**, so fixed command templates actually reach you.
- 🪟 **Windows, properly.** The shell tool uses Git Bash when you have Git (else PowerShell with the settings that make npm work), returns when a command leaves a server running, and never waits on a hidden prompt. Edits keep a file's line endings. `@src\main.py` works. `install.ps1` no longer needs git or claims success on failure.
- 🛡️ **Allowlist hardened.** `git status & del notes.txt`, a second command on a new line, `echo x > file` and `$(…)` no longer ride through on an allowlisted first word.

## Shorter

- ✂️ A connection failure is **four lines**. `/why` (or `chode why`) has the full walkthrough.
- ⌨️ **Hints you can type.** Started from a checkout, `chode setup` in a hint becomes `.\chode-start setup`.

## More tuna cans

- 🥫 The ORDER score reads in cans. `/ship` stacks one, `/release` a six-pack. `/cans` shows the shelf.
137 offline tests, including a fake vendor CLI that drives the bridge end to end. Full details in [CHANGELOG.md](https://github.com/chchchadzilla/chode/blob/main/CHANGELOG.md). Wheels and sdists are attached below.
