# Changelog

All notable changes to CHODE are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/) · Versioning: [SemVer](https://semver.org/).

## [2.0.4] - 2026-12-16

### Fixed
- **On Windows the Deck's link could answer `{"error": "not found"}`.** Reported the day 2.0.3 went out: the
  terminal said the Deck was open, and its link opened that error. An older Deck was still running on the same
  port. Python's web server asks for `SO_REUSEADDR`, which on Windows means "bind even if another program is
  listening here", so the new Deck started on a port whose visitors went to the old one, and the old one does
  not know the new key. The Deck now asks Windows for the port exclusively, so a port in use fails to bind as
  it does on Linux and macOS, and after binding it asks the port for itself by its key and moves on if another
  program answers. When the usual port is busy it says so and names the port it took. This also closes a hole:
  another program on the computer could have bound over a running Deck's port the same way.
- An old Deck link opened in a browser now says in words that it belongs to an earlier Deck and where the new
  link is, where it showed `{"error": "not found"}`.
- **Race never worked on Windows.** Reported the same day: `git checkout failed: error: object directory
  C:/.../.git/objects? does not exist; check .git/objects/info/alternates`. The "?" is a carriage return. A
  runner's private copy reads the project's history through git's `alternates` file, and CHODE wrote that file
  as text, which on Windows puts `\r\n` where the program wrote `\n`; git took the `\r` as part of the path.
  Every file git reads (`alternates`, the ignore lists) is now written byte for byte, and text handed to git on
  its input goes in as the bytes it was given. Windows still cannot be run here, so the tests make text files
  behave the way they do there and then run a real race with real git: the reported error appears without the
  fix and not with it.
- **Keep said you had edited files you had not touched**, in a project whose files are stored with Windows
  line endings while git's `core.autocrlf` is on (Git for Windows turns it on). Found here while forcing
  Windows line endings onto every Race test, not reported. Git leaves such a file alone, but CHODE compared it
  after converting its line endings, so a file the runner changed came up as "you changed it too", a file it
  removed as a conflict, and an undo skipped it as "edited since". A file now counts as untouched when its
  bytes are the stored ones or when git would store it as the same thing.
- Verified here: 268 tests.

## [2.0.3] - 2026-12-15

### Fixed
- **Opening the Deck could look like a frozen terminal.** Reported from Windows PowerShell the day 2.0.2 went
  out. `chode gui` did all of its start-up work (checking the model, starting MCP servers, the automatic
  backup) before it printed a word, on a screen the menu had just cleared, and on Windows the waits in that
  work swallow Ctrl-C until they end. Once it was up, it printed one line and then ignored the keyboard. Now
  the link is printed and the browser opened at once, and start-up runs behind the page, which says "Warming
  up" if that takes more than a moment and sends what you typed when it is done. The window says in plain
  words that it is the Deck's engine and is not frozen, and it answers: **o** opens the page again, **q**
  stops the Deck (Ctrl-C still works). Closing the Deck saves the session first and is given 30 seconds for
  the rest.
- **Starting CHODE in a big folder that is not a project took minutes.** The automatic backup visited every
  file before it looked at its size limit: 76 seconds of silence in a test folder of 300,000 files, far longer
  in a real home folder. The walk now stops the moment a limit is passed (`order.backup_max_mb`, and the new
  `order.auto_backup_max_files`, 20,000), the automatic backup never runs in your home folder or at the top
  of a drive, and at start-up it gets two seconds before it carries on in the background. A backup that is cut
  off is no longer left behind looking like a finished one. The search index's walk has a limit of the same
  kind.
- **Slow MCP servers were waited for one after another**, 30 seconds each. They now share one 30 seconds, and a
  server that is late joins when it is ready.
- **Three rows of the main menu sat one column to the left.** The icons of *Open the Deck*, *Tuning* and
  *Health check* were characters that terminals draw narrower than the others. All twelve are now the same
  width, and a test holds that.
- A Deck that could not find a free port, opened with `/gui` from a chat, left that chat talking to a page that
  never opened. It now says what to do and hands the chat back.
- The Deck's terminal no longer gets a status line printed into it after every answer.
- Verified here: 256 tests.

## [2.0.2] - 2026-12-14

### Changed
- **A new look.** CHODE has a mascot and a banner. The banner opens the README, the landing page and the
  release notes. The icon cut from it sits next to the name on the landing page and in the Deck, is the tab
  icon of both (the Deck still draws its count of waiting runners on top), and is the picture on the Windows
  shortcut the installer makes (`chode.ico` ships inside the package). Both pages still load nothing: the
  pictures are carried inside the page, which makes the landing page 91 KB instead of 23. The pictures live in
  `assets/chodebanner.png` and `assets/chodeicon.png`; `scripts/make_art.py` makes everything else from them,
  including `assets/chodesocial.png` for the repository's social preview.
- The icon `chode banner` makes for your own project uses a new font-free mark: a "C" in two colours with a
  prompt chevron inside, drawn as plain shapes, so it looks the same on every computer.

### Fixed
- **`chode race --help` started a race.** The word `--help` was taken as the task, so the project was copied,
  sent to the brains and the quota was spent on a task nobody meant; `chode side --help` did the same with one
  runner. Found the day 2.0.1 went out, by running it. `--help` and `-h` now print the options for `race`,
  `side` and `runs` and start nothing. A mistyped option (`--chekc "pytest -q"`) or one missing its value
  (`-n`) is refused with the list of options, where it used to become the first word of the task. The same
  holds for `/race` and `/side` in a session and for the Deck's box. A quoted task that opens with a dash
  (`chode race "--help flag is broken, fix it"`) is still a task.
- Verified here: 245 tests.

## [2.0.1] - 2026-12-13

**Race.** Written after taking Orca (the desktop "agent IDE") apart: its docs and source as they stood on 12 December
2026, its v1.4.308 release, and what its users report. Orca's own docs call racing several agents on one task its "killer move", and then list seven steps
to do by hand. In CHODE it is one command, and the things Orca's issue tracker shows going wrong around it (work
lost to shared git state, runs that fail silently, hidden processes, a default of no permission prompts) are
designed out. Each bullet below says which.

### Added
- **`chode race "<task>"`** (and `/race`). One task goes to several brains at once: the one in use plus the others
  you set up (a signed-in subscription, a key, a local server), or the ones you name with `--with claude,codex`.
  With a single brain, two runners take different approaches. A live board shows each runner; when they finish
  you see what each one did and keep one. `--check "<cmd>"` runs your tests in every runner's copy. `--json`
  for scripts. A race uses the brain you are on, then the others you set up; it never adds the free community
  model on its own, and a runner never switches brains: if its brain fails, that runner shows Failed.
- **`chode side "<task>"`** (and `/side`). One runner in the background while you keep working; the next prompt
  tells you when it needs you or has finished.
- **`chode runs`** (and `/runs`): `board`, `diff`, `keep`, `undo`, `tell`, `stop`, `drop`, `clean`, `trash`.
- **A runner works in a private repository, not a git worktree.** It is made from a snapshot of the folder as
  it is (uncommitted and untracked files included) without touching your index, HEAD, branches or stash, and it
  only reads the project's history. Its stash, branches and config are its own, it has nowhere to push, and
  nothing it writes lands in your repo. (Worktrees share one stash: an open Orca issue describes one agent's
  stash command affecting another's work.) A plain folder works too and gets no `.git`.
- **Keep is all or nothing, and can be undone.** A file is replaced only where it is still what the runner
  started from; where you edited too, it is merged line by line; if that would conflict, nothing is written.
  `undo` puts your files back and leaves alone anything you changed since.
- **Drop parks first.** A runner's whole diff is saved as a patch before its copy is removed, together with the
  ignored files it changed; if they cannot be saved, the copy stays. Parked work is deleted after 14 days.
- **Work a diff can't show is never called "no changes".** A runner that only touched files your ignore rules
  hide (an edited `.env`), or wrote into a folder that is a git repository of its own, is listed with what it
  left, and its copy is not cleared until you say so. Tools' by-products (`node_modules/`, `__pycache__/`) are
  not counted as work, and are no longer copied for every runner in a project without a `.gitignore`.
- **Exact state, six words:** Needs you, Working, Done, Failed, Stopped, Stale. A runner reports through files it
  writes itself, so a dead runner is *Stale*, never "ready". Its permission requests appear on the board and in
  the Deck; in `ask` mode a runner may edit its own copy and still asks before every command.
- **No hidden runners.** A runner is one process that ends with its turn. Leaving a session with runners still
  working asks what to do with them, and `chode runs` lists every one with the disk its copy uses.
- **The Deck is the fleet's wall.** Every runner of a run side by side with Allow and Deny on the card; counts in
  the header, the tab title and the tab icon; a runner's changes as a diff where you click a line number, write
  notes and send them back with the code they point at; keep, undo, drop, stop and tell; Race and Side from the
  composer; a stop button for the session; history with search and resume; file attach by drop; a search palette
  (Ctrl K); one settings sheet; a phone layout; dark and light. One page, no framework, nothing from the network
  (now enforced by a Content-Security-Policy header).
- **`chode privacy`** (and `/privacy`): every address CHODE can contact with your settings, worked out from the
  live config. A test holds every host name in the source to an allow-list.
- **`chode uninstall`**: removes the shortcuts the installer made, stops live runners, asks before deleting your
  data (only CHODE's own files in `~/.chode`; anything else in that folder is left and named), and prints the
  command that removes the program the way it was installed here (pip, pipx, or `install.sh`'s own environment).
- **`chode sessions [words]`**, and `/resume <words>`: find a past session by what was said or by what the tools
  did (a file name, a command).
- **A landing page** (`site/index.html`) that is one request and 23 KB: what CHODE is in plain words, the
  install line, a real dated transcript, what each brain costs, and a dated, sourced comparison with Orca that
  also says where Orca is the bigger tool.

### Changed
- **Windows install is one paste.** `install.ps1` gets Python for you when there is none (winget, or the
  python.org installer, which it runs only if it is signed by the Python Software Foundation), installs into a
  per-user Python so `chode` lands on the PATH, and leaves a **CHODE** shortcut on the Desktop and in the Start
  menu plus a `Documents\CHODE` folder. No registry edits, no PATH edits of its own.
- **`install.sh` no longer needs git**, checks for Python 3.9+, and where pip can't install for your user (a
  locked system Python on Debian, Ubuntu or Homebrew; a Python without pip; inside a virtual environment) makes
  a private environment instead of printing pip's error.
- **A permission card in the Deck waits for you** for a whole day. It used to be denied after 15 minutes.
- **A switch off this computer says so.** When the lifeline moves a session from a model on your computer to a
  brain that is not, the notice now says that what you send goes there, and how to forbid it
  (`/config fallbacks false`).
- The README's start section is three steps and says "press Enter": the first run needs no setup.

### Fixed
- **A runner's work could be read as "no changes" and cleared away.** CHODE's own search index adds `.chode/` to
  `.gitignore`, and git refuses a pathspec that points into an ignored folder; the failure was swallowed. Found by
  racing two runners on a real Claude subscription, before release. Reading changes no longer uses that pathspec,
  a failure to read them is shown and never treated as empty, and a copy whose changes cannot be parked is never
  removed.
- **An edit made in the same second as a checkout could be missed** by change detection (git's stat cache).
- **A model allowed to edit files could grant itself the right to run commands** by writing into `.git/` (a hook,
  a filter) or into CHODE's own `.chode/hooks.json`, `permissions.json`, `config.json` or `mcp.json`. Those
  writes now need a typed `yes` in every mode, like a dangerous command.
- The Deck: an oversized upload left its body on the connection; markdown links now open with `noreferrer`.

### Fixed before release, found by adversarial review
Reviewers were given this version and one job: break it. The first round reported 30 problems, each with a script
that reproduces it; a second round, set on the fixes, reported 12 more. All 42 are fixed and none of the scripts
reproduces any longer.
- **Commands that never ask could write files.** `git diff --output=<file>` and `git log --output=<file>` rode
  through on the default allow-list, so a model could overwrite any file unasked, and by writing a copy's
  `.git/config` make git run a program in your session the next time the board refreshed. Such options now
  ask, `git branch` is allowed only in its listing forms, and CHODE reads a runner's changes through git
  bookkeeping of its own: nothing a runner writes into its copy's `.git` is ever consulted. The second round
  showed the first fix read the text while the shell runs the words: `"--output=x"`, `--outp\ut`,
  `${IFS}--output` and `> $null"file"` still got through. The check now works on the words the program
  receives, for the shell that will read the line, and anything unusual (a variable, an escape character, a
  bracket outside quotes) simply asks.
- **`.git` under another name.** `.GIT`, `.git.`, `GIT~1` and `.git::$INDEX_ALLOCATION` open `.git` on Windows
  and got past the typed-`yes` prompt. They are recognised now, as are CHODE's own control files.
- **Keep and undo were wrong for a folder that became a file** (or the reverse), for symlinks, and for file
  names with quotes or line breaks; a keep could write through a symlink to a file outside the project; and a
  keep cut off half-way could not be undone. Keep now refuses anything that would swallow files the runner
  never saw, never writes through a link, records what it will do before the first write, and undo is exact.
- **Stop** could miss a runner in its first instant or during a long setup command, could signal an unrelated
  program that had been given a dead runner's process id, and left behind what a runner had started in the
  background. A runner is now known by its process id and start time, is marked Stopped only once it is gone,
  and takes what it started with it. A runner whose id was recycled no longer shows Working for ever.
- **Answering "always allow" to a runner** saved the runner's private switches (no backups, no auto-commit, its
  brain) into your config. Only the answer is saved now.
- **A runner whose brain failed could fall back to the free community model.** A runner is one brain.
- A run cut off while its copies were being made left folders nobody listed; `runs clean` stopped at the first
  copy it could not park; a folder that is a brand-new git repository made the whole snapshot fail.
- **Work in ignored folders was still lost on drop** when the project had a folder of the same name, when the
  folder was new, under `.chode/`, in a repository the runner had started but not committed to, or past the
  200th file. Ignored folders are now looked into file by file and everything is parked. A new file in a
  tracked folder with a junk-like name (a package called `venv`) was hidden from the diff; it no longer is.
- A keep cut off while writing into a new folder that replaces one of your files did not put the file back;
  keeping again after a keep that finished a moment before the process died wiped its undo record; undo could
  write through a link you made after the keep; an exec bit you set after the run started was dropped; a file
  that became a link with the same text was skipped; a file whose name is not valid UTF-8 was skipped silently
  (the keep now stops and names it).
- `stop` trusted a process handle from an earlier start of the same runner and could signal a process id that
  was no longer the runner's.
- Hardening from a third pass: one keep or undo at a time per project (two at once could each check, then both
  write); an unquoted wildcard in an allowed git command asks (the shell turns `*` into file names, and a file
  can be called `--output=x`); a folder merely called `venv` is looked into like any other; a forced drop
  says what it did not park.
- **The Deck:** the bare address redirected to the keyed link, so any program on the computer could get the key
  (it no longer does, and requests from other sites or a wrong `Host` are refused); resuming a past session
  wrote it over the one you had left (in the terminal's `/resume` too); **Stop** waited for the model's first
  word (seven seconds, measured; now about half a second); a stop between two tool calls left the conversation
  in a state the model refuses; `/plans` waited for a keyboard the page doesn't have; the diff view dropped
  removed lines that begin with `-- ` and added ones that begin with `++ `; a refused Tell lost what you typed.
- **`chode privacy`** called `ollama`, `lmstudio` and `local` "this computer" even when the config pointed them
  at another machine. It goes by the address now.
- **Installers:** the Python installer is told `InstallLauncherAllUsers=0` (its default asks for an
  administrator); the path of the Python it found is read from a UTF-8 file, not off the console, where an
  accent in the user's folder name arrives garbled in Windows PowerShell 5.1.

### Notes
- Verified here: 243 tests; the reviewers' reproduction scripts re-run against the fixes; every command line
  the allow-list approves, out of 235 hostile ones, executed in real sh, bash and PowerShell 7 with nothing
  changed on disk; the Deck driven in
  headless Chromium (race, review notes, keep, undo, stop, a refused Tell, phone layout); a real two-runner race
  on a Claude subscription; `install.sh` and `install.ps1` run with stand-in commands under sh and PowerShell 7;
  the Orca facts on the landing page re-checked against its release page, issue tracker and source.
- Not verified: anything on a real Windows machine (winget, the python.org installer, shortcut creation, Windows
  PowerShell 5.1 itself, runners when the terminal closes); races on Codex and Gemini subscriptions.
- Not in this release: Orca's phone app, bots and connectors, built-in browser and computer use.

## [2.0.0] - 2026-12-12

**CHODE 2 — thiccer, shorter, more tuna cans.** The Plan Bridge was rebuilt after "it's giving errors when trying to
ride claude", and checked against the real, current `claude`, `codex` and `gemini` CLIs.

### Fixed
- **`ride` and the plan providers only worked from inside the CHODE checkout.** The vendor CLI was told to start
  `python -m chode`, which fails with "No module named chode" from any other folder unless CHODE is pip-installed.
  The launch spec now carries `PYTHONPATH`, so it starts from anywhere, installed or run from a checkout.
- **Codex.** `--full-auto` no longer exists (codex 0.177): CHODE now passes `-s read-only` / `-s workspace-write` /
  `--dangerously-bypass-approvals-and-sandbox`, after `exec`. The `-c mcp_servers.chode.env=…` override was JSON, which
  codex rejects ("expected a map") — and Windows paths broke the command value; both are emitted as TOML now.
- **Gemini.** The headless bridge never had CHODE's tools: Gemini CLI only reads MCP servers from settings files. They
  are mounted through a private `GEMINI_CLI_SYSTEM_SETTINGS_PATH` file. `--resume <id>` was wrong (it takes an index).
- **`ride codex` / `ride gemini` wrote your private global notes into the project** (a context block in `AGENTS.md` /
  `GEMINI.md`, and a `.gemini/settings.json` with machine paths). Nothing is written into the project any more.
- **CLI errors shown as answers.** A usage limit, an unknown model or an error result from any of the three CLIs was
  displayed as the model's reply. They are classified errors now; an unknown model falls back to the plan's default.
- **Windows shell tool.** It ran stock Windows PowerShell 5.1, where npm's `.ps1` shims are blocked by the execution
  policy, `&&` is a syntax error and `>` writes UTF-16. It now uses Git Bash when Git for Windows is installed (never
  WSL's `bash.exe`), else PowerShell with `-NonInteractive -ExecutionPolicy Bypass` and UTF-8 output, and the system
  prompt tells the model which shell it has. `shell` in the config pins one (`bash` · `powershell` · `cmd`).
- **A command that left a server running never returned** on Windows after its timeout, and any command could sit on
  a hidden "Ok to proceed? (y)". Commands now run with no keyboard attached, and on timeout or Ctrl-C the whole process
  tree is stopped and the partial output returned.
- **Allowlist bypass (security).** In `ask` mode `git status & del notes.txt`, a second command on a new line,
  `echo x > file`, `$(…)` and backticks were auto-approved on the allowlisted first word, and `bash_deny` never saw the
  later commands. Every command in the line must now be allowlisted (as whole words: `cat` no longer allows
  `catastrophe.sh`), and none may write a file or nest another command. `2>&1` and `>/dev/null` are still fine.
- **Line endings.** `edit_file` / `write_file` rewrote every line ending in the file to the platform's (a one-word
  edit showed the whole file as changed; shell scripts got `\r`). A file keeps the endings it has, including the
  lines an edit adds.
- **`generate_image` stays in its lane.** It writes image files only (`.png`, `.svg`, `.jpg`, `.webp`), and a path
  outside the project or in a sensitive folder is flagged like any other write. During a ride it never overwrites an
  existing file, because Gemini and Codex don't ask before an MCP call and there is no `/undo` from there.
- **Windows paths in the prompt.** `@src\main.py` attached a folder listing, `@C:\…` attached nothing, and a line
  ending in `\` was swallowed as a continuation.
- **UTF-8.** Git file names, `ollama pull` progress, hooks, `gh` and VS Code extension output were decoded with the
  Windows code page (backups silently dropped non-ASCII file names). A `config.json` saved with a BOM (Notepad,
  PowerShell) was discarded as unparsable; an unparsable one is now copied to `config.json.broken` before anything
  overwrites it.
- **`install.ps1`** printed "installed" whatever pip did, used `--user` inside a venv, needed git, accepted the
  Microsoft Store's fake `python`, and closed the window on failure. It installs from GitHub's zip, checks each step,
  and prints a next step that exists.
- **npm shim parsing** could pick `node.exe` (the shim's runtime probe) as the program when it sits next to the shim
  (nvm-windows, scoop, custom prefixes).
- **CLI not found right after installing it.** A terminal opened before the install has a stale PATH; CHODE also looks
  in `%APPDATA%\npm`, `~/.local/bin`, `~/.claude/local` and friends.
- **`chode ride claude --resume X`** reached the CLI as `X --resume` (argument order was scrambled); `ride` and
  `mcp-serve` arguments are forwarded verbatim.
- **Templates never updated.** 1.x saved a full copy of the defaults into every `config.json`, pinning users to old
  command templates. CHODE now saves only what differs from the defaults (atomically), and a saved copy of a 1.x
  default template follows the current default.
- `"{cwd}"` (or any placeholder name) typed in a prompt was substituted by a custom template; each token is
  substituted once now. `chode-start.bat` ignored an active venv (`py -3`); the launcher's `pip install --user requests`
  failed inside a venv. `claude -p` waited 3 s for stdin on every bridged turn.
- **Plan Bridge on Windows.** npm installs `claude`/`codex`/`gemini` as `.cmd` shims; CHODE's multi-line prompt went
  through `cmd.exe` and died with "The syntax of the command is incorrect." CHODE now reads the shim and runs the real
  program (`bin\claude.exe`, or `node <script>`) directly — for the bridge, sign-in, and `/ride`.
- **Signed-out Claude Code is an error, not an answer.** `claude -p` reports "Not logged in · Please run /login" as an
  `is_error` result; CHODE used to show that as the model's reply, so nothing fixed it. It is now an `auth` error.

### Added
- **The link: bridged tools run in your CHODE session.** A plan model's tool calls come back over a localhost socket
  and run through the normal pipeline — hooks, the permission prompt in CHODE's own UI (terminal or Deck) with the diff,
  checkpoints, redaction, tool cards. On a plan you now get `/undo`, skills, todos and your own MCP servers' tools.
  Before, the MCP child prompted on the terminal behind the spinner and bridged edits could not be undone.
- **Prompt on stdin, system prompt in a file.** Nothing you type meets a shell, a quoting rule, or Windows' 32,767-character
  command-line limit. Templates that still use `{prompt}` work and are length-checked.
- **`chode ride` grew up.** It self-tests CHODE's tool server before launching and says exactly what is wrong; mounts only
  the tools the vendor TUI lacks (memory, search, ORDER, backup, ship, images) in a hosted mode that never prompts on the
  TUI's terminal; and returns to CHODE when you quit.
- **Zero-config prefers your plan.** With nothing configured, CHODE uses a subscription CLI that is installed and signed
  in before it reaches for a free model (`plan_fallback: false` to opt out). The first-run menu says "press Enter to
  start coding" instead of sending you to the setup wizard.
- **`chode doctor` proves the bridge** per installed CLI: found (and what really runs behind an npm shim) → runs →
  signed in → tool server starts from any folder.
- **Shorter failures.** A connection failure prints four lines: what happened, the first thing to do, a free way to keep
  working, where the rest is. `/why` and `chode why` give the full walkthrough.
- **Hints you can type.** Started from a checkout there is no `chode` command; every hint (`chode setup`, `chode fix`…)
  is rewritten to what starts CHODE on this machine (`.\chode-start setup`).
- **More tuna cans.** The ORDER score reads in cans (🥫🥫🥫🥫🥫 is a full shelf). `/ship` stacks a can, `/release` a
  six-pack; `/cans` and `chode cans` show the stack.
- MCP server: stdout is reserved for JSON-RPC (stray prints go to stderr), UTF-8 stdio, `isError` on failures,
  `instructions` in `initialize`, `--host` and `--ask-on-tty`. Standalone it no longer prompts on a terminal the host
  may be drawing on.
- Tests: a fake vendor CLI (`tests/fake_cli.py`) drives the bridge end to end offline; 51 new tests (137 total).
- **Sign-in when it's needed.** The first time a plan CLI says it's signed out, CHODE opens its sign-in
  (`claude auth login` / `codex login` / `gemini`) — inline in the terminal, or in its own window from the GUI —
  waits, and retries the message. Once per session; after that it's a clear `[auth]` error with what to do.
- **`/login [claude|codex|gemini]`** — sign a plan CLI in on demand (terminal or GUI).
- **`/fix` / `chode fix` handle plan providers.** They check sign-in status, open the sign-in, and verify the provider
  answers, instead of "fixing" with a ping that passed on the error text. They no longer switch you off your plan.

## [1.0.2] - 2026-10-19

The "it still didn't work" release — from a real first-run failure: `HTTP 400 from anthropic: "temperature is
deprecated for this model."`, a saved model name of `anthropic/opus-5.5`, and a trailing "tip: run chode import".

### Added
- **Model names, normalized and verified.** `config.normalize_model` turns human spellings into API ids
  (`anthropic/opus-5.5` / `Opus 5.5` → `claude-opus-5-5`, `gpt5 mini` → `gpt-5-mini`, `models/gemini-2.5-flash` →
  `gemini-2.5-flash`; OpenRouter ids untouched) — applied on config load, `/model`, `/provider p m`, `/config model`,
  `chode --model`, the wizard and the fixer. `lifeline.verify_model` then checks the name against the provider's **live**
  model list the moment it is set and announces the correction (`'mock-l' isn't a model local knows → using 'mock-1'`);
  it never replaces a totally unrelated name.
- **Parameter self-healing.** A 400 that names a request setting (`temperature`, `top_p`, `top_k`, `max_tokens` …) drops
  it (or renames `max_tokens` → `max_completion_tokens`), retries, and remembers it **per model** (`param_quirks`).
  Known cases are gated up front: Claude 4.7+/5.x and OpenAI reasoning models get no sampling params; Claude ≤ 4.6,
  OpenRouter, Ollama, Groq, Gemini … do.
- **`/sampling`** (also `chode sampling`, launcher menu → *Tuning*, an optional wizard step): see exactly what is sent to
  the current model and why anything is withheld; set temperature / top_p / top_k **globally, per provider or per
  model** (`sampling.overrides`); `default` = let the provider decide; `edit` opens a submenu; `reset`, `forget`.
  A per-model override deliberately bypasses the gate and clears a remembered rejection.
- **The failure block.** Every connection failure (wizard test, `chode health`, in-session) now prints
  `lifeline.what_now`: *what happened* · *what CHODE already did* · *do this now* (specific per error kind: keys page +
  env var + key prefix for `auth`; the corrected name for `not_found`; the setting to flip for a rejected parameter;
  `ollama serve` for a dead local server; proxy/base-URL for `network`) · *three free ways out for this machine* ·
  `/fix` / `chode fix`. `PROVIDER_KEYS` (where to get a key) and `KEY_PREFIXES` added. The import tip only prints after
  a successful test.
- **Import from other drives and any folder.** `chode import --drives` / `/import --drives` (or yes when asked) walks
  every other mounted drive — Windows drive letters, `/Volumes/*`, `/media/*`, `/run/media/*/*`, `/mnt/*` incl. WSL's
  `/mnt/c` — bounded (depth ≤ 4, seconds per drive, system/media folders skipped) for agent homes (`.claude`, `.codex`,
  `.cursor` … under any `Users/<name>`) and stray `SKILL.md` folders, labelled `Claude Code @ E:` / `skills folder @ E:`.
  `chode import <folder…>` / `/import <folder>` takes a skill, a skills folder, a copied `~/.claude` or a project.
- Mock server: `reject_params`. 15 new tests (86 total).

### Fixed
- Command flags after a sub-command (`chode import --yes`, `chode index --full`, `chode ship --no-push`,
  `chode release --draft`, `chode order --json`) were rejected by argparse; they now reach the command.
- `bad_request` hint for a rejected parameter no longer says "try another model".
- The fixer's `set_config` accepts `sampling.*`; Claude Code settings found on other drives keep their drive label.

## [1.0.1] - 2026-10-17

### Added
- **The lifeline.** CHODE no longer dies on a connection error:
  - requests retry on network errors, 429 and 5xx with exponential backoff (`Retry-After` honored); bad keys
    and unknown models are not retried;
  - every failure is classified (`auth` · `not_found` · `rate_limit` · `overloaded` · `network` · `bad_request`)
    and carries a one-sentence hint plus the provider's docs URL;
  - rejected model names are auto-corrected against the provider's live model list (`sonnet`/`opus`/`haiku`
    mean "the newest you have"; retired ids resolve to their newest sibling), then the provider's known-good list;
  - a **fallback ladder** (`fallbacks: "auto"`): other keys → local servers that are actually running → the
    keyless free rung; every switch is announced and session-only (`/provider keep` saves it);
    `last_known_good` is remembered automatically;
  - a **startup guarantee**: a provider that can't possibly answer (no key, server down) is swapped at boot;
  - **`chode fix` / `/fix`**: the connection doctor — a small agent on whatever rung answers, with
    `list_models`, `test_connection`, `set_config` (never API keys) and `web_fetch` for the docs, following the
    built-in `connection-doctor` skill;
  - `chode lifeline` / `/lifeline`: what can answer on this machine and in what order;
  - new providers: `pollinations` (free, keyless, community-run) and `huggingface` (free tier);
  - setup wizard: **"Just make it work (free)"** and **"Free key, 2 minutes"** (opens the signup page for
    Gemini / Groq / OpenRouter / Mistral / Cerebras / Hugging Face); failed connection test offers the doctor;
  - every connection error in a session prints a numbered playbook of free ways out.
- Mock server gained `fail_with`, `valid_models`, `models`, `retry_after` and an Ollama-style `/api/tags`; 11 new tests.

### Changed
- A session fallback is never persisted as the default; `save_config` keeps the user's chosen provider.
- Tests isolate the config file per test.

## [1.0.0] - 2026-10-12

The thicc release. CHODE grows from a single 2,900-line file into a proper package with
twelve new feature areas, a test suite, CI, a browser GUI and a real brand.

### Added
- **Plan Bridge** — `claude-plan`, `codex-plan`, `gemini-plan`, `custom-plan` providers that drive the
  official vendor CLIs in non-interactive mode with CHODE mounted as an MCP server, so your existing
  subscription is the brain and CHODE's tools/permissions/memory are the hands. `chode ride <cli>` for
  the interactive handoff. Command templates live in config so flag changes are a one-line fix.
- **CHODE as an MCP server** (`chode mcp-serve`) — any MCP client (Claude Code, Codex, Gemini CLI,
  Cursor, VS Code) can use CHODE's guarded file/shell tools, search, memory, ORDER, backups and ship.
  Asks permission on the controlling terminal when one is attached.
- **The Gulp** (`chode import` / `/import`) — one-click import from 20+ agents (Claude Code, Codex,
  Gemini CLI, Antigravity, Cursor, Windsurf, VS Code family, Cline, Roo, Kilo, Continue, Copilot,
  OpenCode, Zed, Kiro, Amp, Junie, Aider, OpenClaw, Hermes): rules → memory, SKILL.md → skills,
  commands/prompts (md + Gemini toml) → slash commands, agents → personas, mcpServers (every known
  format incl. Codex TOML and OpenCode) → MCP, permissions → allow/deny, hooks → hooks, VS Code AI
  extensions → report. Secrets stripped on import. Idempotent.
- **Persistent memory** — native reading of CHODE.md / AGENTS.md / CLAUDE.md / GEMINI.md /
  .cursorrules / CONVENTIONS.md / copilot-instructions; episodic memory store (facts, preferences,
  decisions, lessons, todos; project + global) with relevance recall into the system prompt;
  `remember`/`recall` tools; `/remember`, `/memories`, `/forget`; end-of-session reflection;
  `chode memory export|clear|add`.
- **Conscience + ledger** — `~/.chode/CONSCIENCE.md` (seeded, injected, self-amended with dated
  lessons after sessions with incidents) and `~/.chode/ledger.jsonl` recording dangerous commands,
  denials, undos, redactions, out-of-tree writes, deny-list hits, injection attempts, bridge runs.
  `/conscience`, `/ledger`, `chode ledger`.
- **ORDER** — 17-check weighted repo audit with a 0–100 "thiccness" score; deterministic scaffold
  (.gitignore per language, MIT LICENSE, CHANGELOG, docs/, CI workflow, CONTRIBUTING, SECURITY,
  git init) that never overwrites; model-driven README/ABOUT.md/tests via the built-in `repo-order`
  skill; `ABOUT.md` spec with story + marketing copy + social posts; rotating tar.gz backups with
  auto-backup; tidy report; `order_status`/`backup` tools; `/order`, `/about`, `/status`, `/tidy`,
  `/backup`, `chode order [fix]`, `chode backup`.
- **Local RAG** — stdlib BM25 index over line chunks (`.chode/index.json`), optional dense embeddings
  via OpenAI-compatible `/embeddings` (hybrid scoring), incremental by mtime, auto-built in the
  background, `search_codebase` tool, `/search`, `/index`, `chode index|search`.
- **Publish** — `/ship` (stage → secret scan → model-written conventional commit → push → create the
  GitHub repo via `gh` or token if missing → optional Hugging Face upload), `autocommit` off|turn|session,
  `/release vX.Y.Z` (version bump across pyproject/package.json/Cargo/__init__, changelog, tag,
  push, GitHub release), `ship` tool.
- **The Deck** — zero-dependency browser GUI (`chode gui`, `/gui`): SSE streaming chat, tool cards,
  diff previews, permission/question cards, mode switch, cost/context, ORDER score, todos, memory
  sidebar. Localhost + per-launch token.
- **Banner generator** — `chode banner` / `/banner` / `generate_image` tool: collision-style SVG and
  PNG banners + icon for any repo; uses OpenAI / Gemini / xAI image APIs when a key exists.
- **Hooks** — `session_start`, `user_prompt`, `pre_tool`, `post_tool`, `session_end`; Claude Code
  hook JSON format accepted as-is (matchers, exit-2 block, `additionalContext`).
- **Sub-agents** — `spawn_agent` tool with depth limit, read-only option, named personas from
  `~/.chode/agents/*.md` (also `.claude/agents`), `agents.subagent_model`.
- **Streaming** for Anthropic and OpenAI-style APIs (graceful fallback when a server ignores
  `stream`), live markdown styling, status line, `@dir` listings, `@file` tab completion, `/diff`,
  `/git`, `/permissions`, `/hooks`, `/agents`, `/commands`, `ask_user` tool, `chode "prompt"` one-shot.
- **Security** — chained-command prefix matching (every segment must be allowed), `bash_deny`,
  project `.chode/permissions.json`, cloud-metadata SSRF guard, prompt-injection detection on fetched
  pages, sensitive-path warnings, config `chmod 600`, secret scan before every commit, ~15 more
  dangerous-command patterns (git reset --hard, cloud deletes, package publishing, DROP TABLE…).
- Packaging: `pyproject.toml`, `pip install`/`pipx` support, `chode` console script, `python -m chode`,
  `install.sh` / `install.ps1`. Opt-in GitHub Actions workflows (3 OSes × 3 Pythons CI, and a release
  builder) — started manually from the Actions tab, never on push, so they cost nothing by default.
- Tests: 60 offline tests (scripted mock LLM with streaming, mock MCP server, CHODE-as-MCP, GUI).
- Docs: rebuilt README, ABOUT.md, CONTRIBUTING, SECURITY, CHODE.md, docs/.

### Changed
- Repository restructured from `chode.py` into the `chode/` package (`cli`, `repl`, `commands`,
  `agent`, `tools`, `permissions`, `llm`, `mcp`, `ui`, `config`, `paths`, `security`, `session`,
  `skills`, `state` + the new modules above). Launchers (`chode-launcher.py`, `chode-start`,
  `chode-start.bat`) now call the package.
- Default Anthropic model is the latest Sonnet; `opus`/`sonnet`/`haiku`/`fable` aliases.
- Setup wizard leads with "how should CHODE think?" (subscription / API key / local & free).
- Menu gained Deck, Import, Plans and ORDER entries.
- Intro animation ends in a dust burst (matching the banner).

### Removed
- `generate_album_cover.py` and unrelated site assets (one contained a hard-coded API key fragment;
  rotate it if it was real).
- The personal portfolio page under `site/`.

### Security
- See "Security" under Added. Also: MCP tool results and GUI payloads pass through the redactor.

## [0.5.0] - 2026
- Cross-platform release: universal Python launcher, Windows PowerShell/cmd shells, MIT license, docs.

## [0.4.0] - 2025
- Single-file Chad Code: agentic loop, skills, MCP client, sessions, permission modes, splash video.
