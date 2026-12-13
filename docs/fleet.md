# Race, Side and runs

Several brains at once, each in its own private copy of your project. You keep the best result.

```
chode race "<task>"              several runners on the same task; watch the board; keep one
chode side "<task>"              one runner in the background while you keep working
chode runs                       what is running, what is waiting for you, what each changed
```

The same three exist inside a session as `/race`, `/side` and `/runs`, and in the Deck as the **Race** and
**Side** buttons and the wall ([gui.md](gui.md)).

Three nouns: your **project**, a **run** (one race or side task), and its **runners**. Six state words, the same
everywhere:

| word | means |
|---|---|
| Needs you | the runner wants to do something that needs a yes or no (usually: run a command) |
| Working | it is thinking, editing or running something |
| Done | it finished its turn |
| Failed | its brain did not answer, or it crashed; the reason is on the board |
| Stopped | you stopped it |
| Stale | it stopped reporting (its window was closed, or it died); what it did so far is still in its copy |

## Starting one

```
chode race "add a dark mode toggle"                       # the brains you have set up, up to 3
chode race "add a dark mode toggle" --with claude,codex   # exactly these
chode race "fix the flaky test" -n 4 --with claude        # four runners on one brain, four approaches
chode race "speed up the import" --check "pytest -q"      # run the check in every runner's copy
chode side "write tests for utils.py"                     # one runner, in the background
```

In a session, options come first and the rest is the task, word for word:
`/race -n 2 --with claude,codex --check "npm test" add a dark mode toggle, don't break the tests`.

- **Which brains.** Without `--with`, a race uses the brain you are using plus the others *you* set up: a signed-in
  Claude / ChatGPT / Gemini subscription, a key you entered, a local server that is running. It never picks the
  free community model for you, and with `fallbacks: false` it uses only the brain in use. `--with` takes provider
  names (`anthropic`, `groq`, `ollama`, `pollinations`, …), `provider:model`, and the short names `claude` and
  `codex` for the subscription bridges.
- **One brain only?** You still get a race: two runners on the same brain, each told to take a different approach
  (the simplest that works; the most robust).
- **Permissions.** Runners use your session's mode. In `ask` they run as `edits`: a runner may change files in
  its own copy without asking, and every command it wants to run still asks you. `plan` mode can't race (a
  read-only runner could change nothing). Dangerous commands always need a typed `yes`.
- **Cost.** N runners on a paid API key cost about N times one run; the start line says so. Subscription and
  local runners cost nothing extra.

## What a runner works on

A **snapshot** of the folder exactly as it is right now: committed, uncommitted and untracked files (ignored
files are left out, as git would). Making it changes nothing you can see:

- In a git repository the snapshot is built with a throwaway index. Your index, `HEAD`, branches and stash are
  not touched, and no branch is created. One hidden ref per runner (`refs/chode/keep/…`) keeps the snapshot
  alive and is removed with the runner.
- In a plain folder (no git), a shadow repository under `~/.chode/fleet/` holds the snapshots. The folder gets
  no `.git`. The whole home folder or a folder with more than 20,000 files is refused with a plain message.

Each runner then gets a **private repository** in `~/.chode/wt/`, not a git worktree. Worktrees share one
stash, one set of branches and one config, so a `git stash pop` or `git branch -D` in one reaches into the
others. A runner's copy only *reads* the project's history: its stash, branches, index and config are its own,
it has no remote to push to, and nothing it writes lands in your repository.

Ignored files a runner needs are copied in: `.env`, `.env.local` and `.chode/` by default (`fleet.copy`).
`fleet.setup` is a command run once in each fresh copy before the runner starts (`npm ci`, for example).

**A copy isolates work. It is not a sandbox.** A command you approve runs on your computer with your access.

## The board

`chode race` shows the board until every runner has finished:

```
  race 1213-011735 · Add a function slugify(text) to util.py …
  ──────────────────────────────────────────────────────────────────────────
   1  claude-plan · sonnet  Done       0:07  1 file +13 −0   check passed (0.0s)
   2  claude-plan · sonnet  Needs you  0:10  no changes      wants: bash $ python3 util.py
  ──────────────────────────────────────────────────────────────────────────
```

When a runner needs you, the board stops, shows the request (with the diff, for a file change) and asks the
same question a normal session would. Ctrl-C asks whether to go **b**ack to the board, **l**eave the runners
working, or **s**top them. When they are done you see what each one said it did, and:

```
  keep which one? (passed the check: 1, 2)   number = keep it · d2 = see runner 2's diff · t2 <message> = send it back to work · x = drop them all · enter = decide later
```

`chode runs board` reopens the board for the newest run. With nobody at the keyboard (`--json`, a pipe), a
runner's request is answered "no", exactly like `chode -p`.

## Keep, undo, drop

| command | does |
|---|---|
| `chode runs` | every run of this project that still has something to show (`--json` for scripts) |
| `chode runs diff <n>` | what runner *n* changed |
| `chode runs keep <n>` | bring its changes into your project, then clear the run away |
| `chode runs undo` | put your files back as they were before the keep |
| `chode runs tell <n> <message>` | send a finished runner back to work; it keeps its conversation and its files |
| `chode runs stop [n]` | stop one runner, or all of them; what they did so far stays |
| `chode runs drop <n>` / `drop all` | discard; the diff is parked first |
| `chode runs clean` | list the copies of finished runners, ask, then remove them (diffs parked) |
| `chode runs trash` | the parked diffs, each with the `git apply` line that brings it back |

Add `--run <id>` to act on a run that is not the newest.

**Keep is all or nothing.** For every file the runner changed, CHODE compares your copy with the snapshot:

- still what the runner started from → the runner's version replaces it;
- you changed it too → a line-by-line merge; if both changed the same lines, **nothing at all is written** and
  you are told which files clashed;
- a file you edited that the runner deleted (or the other way round), or a binary file both changed → a clash,
  never a silent overwrite.

Everything keep is about to touch is backed up first. `undo` restores those files exactly, and leaves alone any
file you edited after the keep (it tells you which). If a file is locked half-way through, what was already
written is put back.

**Drop parks, then removes.** A runner's whole diff is written to `~/.chode/fleet/<project>/trash/` as a patch
before its copy goes away, and kept for 14 days. If the diff cannot be written, the copy is **not** removed and
you are told where it is. Nothing is cleared automatically except a run in which no runner changed anything.

## No hidden runners

- A runner is one process that ends when its turn ends. There is no daemon.
- Leaving a session with runners you started still working asks: **w**ait, **s**top, or **l**eave them.
- Coming back, the first prompt tells you once that a runner needs you or that a run finished.
- `chode runs` always lists every runner with a copy on disk and how much space the copies use.
- On Windows, closing the terminal stops its runners; they show as *Stale* and their work so far is kept.
  On macOS and Linux they keep going.

## Limits, said plainly

- Needs git on the PATH (`winget install --id Git.Git` on Windows). The rest of CHODE does not.
- Files tracked with Git LFS appear in a copy as their small pointer files, and submodules as empty folders.
- A check command is yours: it runs in each copy with your access, like any command you type.
- The copies are full checkouts of the working files. A large project times several runners takes disk space;
  `chode runs` shows how much, and keeping or dropping frees it.

## Configuration

```json
"fleet": {
  "runners": 3,                 // how many a race starts when you don't say
  "max_runners": 6,
  "check": "",                  // run this in every runner's copy when it finishes
  "setup": "",                  // run this once in each fresh copy
  "copy": [".env", ".env.local", ".chode"],
  "notify": true                // ring the bell / notify when a runner needs you or a run finishes
}
```
