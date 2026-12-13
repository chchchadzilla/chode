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

- **Which brains.** Without `--with`, a race uses the brain you are on, then the others *you* set up: a signed-in
  Claude / ChatGPT / Gemini subscription, a key you entered, a local server that is running. It never adds the
  free community model on its own; if that is the brain you are already on (a fresh install with nothing else
  set up), the start line says the task and files go to a public service. With `fallbacks: false` a race uses
  only the brain in use. `--with` takes provider names (`anthropic`, `groq`, `ollama`, `pollinations`, …),
  `provider:model`, and the short names `claude` and `codex` for the subscription bridges.
- **A runner is one brain.** It never switches to another one. If its brain does not answer, that runner shows
  *Failed* with the reason; your project is not quietly sent somewhere else.
- **One brain only?** You still get a race: two runners on the same brain, each told to take a different approach
  (the simplest that works; the most robust).
- **Permissions.** Runners use your session's mode. In `ask` they run as `edits`: a runner may change files in
  its own copy without asking, and every command it wants to run still asks you. `plan` mode can't race (a
  read-only runner could change nothing). Dangerous commands always need a typed `yes`.
- **Cost.** N runners on a paid API key cost about N times one run; the start line says so. Subscription and
  local runners cost nothing extra.

## What a runner works on

A **snapshot** of the folder exactly as it is right now: committed, uncommitted and untracked files. Left out:
what your `.gitignore` ignores, and what tools leave behind by merely running (`node_modules/`, `__pycache__/`,
virtual environments, caches) unless your project tracks it or your `.gitignore` says otherwise. So a project
with no `.gitignore` does not get its `node_modules` copied for every runner. Making the snapshot changes
nothing you can see:

- In a git repository the snapshot is built with a throwaway index. Your index, `HEAD`, branches and stash are
  not touched, and no branch is created. One hidden ref per runner (`refs/chode/keep/…`) keeps the snapshot
  alive and is removed with the runner.
- In a plain folder (no git), a shadow repository under `~/.chode/fleet/` holds the snapshots. The folder gets
  no `.git`. `.env` files stay out of the snapshot (they are copied in, see below); `build/`, `dist/` and
  `vendor/` are included, because nobody has said they are throwaway. The whole home folder, or a folder with
  more than 20,000 files or 500 MB, is refused with a plain message.

Each runner then gets a **private repository** in `~/.chode/wt/`, not a git worktree. Worktrees share one
stash, one set of branches and one config, so a `git stash pop` or `git branch -D` in one reaches into the
others. A runner's copy only *reads* the project's history: its stash, branches, index and config are its own,
it has no remote to push to, and nothing it writes lands in your repository.

Ignored files a runner needs are copied in: `.env`, `.env.local` and `.chode/` by default (`fleet.copy`).
`fleet.setup` is a command run once in each fresh copy before the runner starts (`npm ci`, for example).

A folder inside your project that is **a git repository of its own** (a cloned theme, a submodule) reaches a
runner as an empty folder: its contents belong to the other repository. The start line names every such folder.

CHODE reads what a runner changed from the copy's *files*, through bookkeeping of its own that the runner was
never given. It never asks the copy's own `.git` anything, so nothing a runner writes there (a setting that runs
a program, a hook, a different branch, deleting `.git` altogether) can run in your session or hide its changes.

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
| `chode runs stop [n]` | stop one runner, or all of them, and whatever they started; what they did so far stays |
| `chode runs drop <n>` / `drop all` | discard; what it changed is parked first |
| `chode runs clean` | list the copies of finished runners, ask, then remove them (changes parked) |
| `chode runs trash` | what is parked, each with how to bring it back |

Add `--run <id>` to act on a run that is not the newest.

**Keep is all or nothing.** For every file the runner changed, CHODE compares your copy with the snapshot:

- still what the runner started from → the runner's version replaces it;
- you changed it too → a line-by-line merge; if both changed the same lines, **nothing at all is written** and
  you are told which files clashed;
- a file you edited that the runner deleted (or the other way round), or a binary file both changed → a clash,
  never a silent overwrite;
- the runner turned a folder into a file, or a file into a folder → done, but only if nothing of yours is in
  the way: a folder that still holds files the runner never saw is a clash;
- the way to a file now leads through a symlink you made since the snapshot → a clash. A keep never writes
  through a link to somewhere else.

What keep is about to touch is written down and backed up **before the first file is written**. `undo` puts
those files back exactly (folders it made go, folders it removed come back, an exec bit you set stays set) and
leaves alone any file you edited after the keep (it tells you which); like keep, it never writes through a
link. A second keep never wipes the record of the first: undo comes first. Only one keep or undo works on a
project at a time; a second one (another window, the Deck) waits a few seconds, then says so. If a file is locked half-way through, or you press Ctrl-C, what
was already written is put back. If the window is closed in the middle of a keep, the next `chode runs undo`,
or simply the next keep, puts the project back first.

**What a diff can't carry.** A runner can also change files your ignore rules hide (an edited `.env`, a report
it wrote into an ignored `data/` or `output/` folder, a new command under `.chode/`), or make a folder that is
a git repository of its own (`git init`, `git clone`). Those are not in its diff, so a keep does not bring them
over. They are never called "no changes" either: ignored folders are looked into file by file, the board says
`only ignored files` and names them, and the copy is left alone until you decide. By-products are not counted
as work: package and cache folders (`node_modules/`, `__pycache__/`, `.cache/`, a `.venv/` that really is a
virtual environment, and the like) and tools' scratch files (`.coverage`, `*.pyc`). A folder with such a name that your project tracks files in (a package called
`venv`, a vendored `node_modules`) is source like any other.

**Drop parks, then removes.** A runner's whole diff is written to `~/.chode/fleet/<project>/trash/` as a patch
before its copy goes away, and every ignored file it changed and every repository it made is copied next to it
(`<run>-<n>.files/`). If that cannot be done, or they add up to more than 200 MB, the copy is **not** removed
and you are told where it is (`chode runs drop <n> --yes` drops it anyway, and says what it did not park). Parked work is deleted after 14 days. Nothing else is removed
without you saying so, with two exceptions that hold no work: a run in which no runner changed anything, and a
run that was cut off before a single runner started.

## No hidden runners

- A runner is one process that ends when its turn ends. There is no daemon.
- `stop` marks a runner *Stopped* only once its process is really gone, and takes what it started with it. A
  program one of its commands left running in the background (a dev server) ends when the runner ends, is
  stopped or is dropped (macOS and Linux; on Windows `stop` ends the runner's whole process tree).
- A runner is recognised by its process id **and** when that process started, so a different program that was
  later given the same id is never taken for the runner and never signalled.
- Leaving a session with runners you started still working asks: **w**ait, **s**top, or **l**eave them.
- Coming back, the first prompt tells you once that a runner needs you or that a run finished.
- `chode runs` always lists every runner with a copy on disk and how much space the copies use.
- On Windows, closing the terminal stops its runners; they show as *Stale* and their work so far is kept.
  On macOS and Linux they keep going.

## Limits, said plainly

- Needs git on the PATH (`winget install --id Git.Git` on Windows). The rest of CHODE does not.
- Files tracked with Git LFS appear in a copy as their small pointer files. Submodules and other folders that
  are git repositories of their own appear as empty folders, and a keep never changes what is inside them.
- A file whose name is not valid UTF-8 can't be kept; the keep stops and names it. Rename it first.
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
