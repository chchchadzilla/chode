"""Races, side tasks and the board: the part of the fleet you see in a terminal.

  chode race "<task>"      one task, several brains at once, each in its own private copy; keep the best
  chode side "<task>"      one runner in the background while you keep working
  chode runs               what is running, what is waiting for you, what it changed; keep · drop · undo

Three nouns only: a *run* (one race or side task), its *runners*, and your *project*. Six state words, the same
everywhere: Needs you · Working · Done · Failed · Stopped · Stale.
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import fleet
from .config import PROVIDERS
from .fleet import LIVE, FleetError
from .ui import bold, cyan, dim, green, red, term_width, yellow

WORDS = {"queued": "Working", "starting": "Working", "working": "Working", "waiting": "Needs you", "checking": "Checking",
         "done": "Done", "failed": "Failed", "stopped": "Stopped", "lost": "Stale"}
_PAINT = {"Needs you": yellow, "Working": cyan, "Checking": cyan, "Done": green, "Failed": red, "Stopped": dim, "Stale": red}
ALIASES = {"claude": "claude-plan", "codex": "codex-plan"}
HINTS = ("Take the simplest approach that fully works.",
         "Take the most robust approach: cover the edge cases and add a test if the project has tests.",
         "If there is a better way than the obvious one, take it and say why.",
         "Change as little as possible to get it done.")
CHECK_TIMEOUT = 900


def word(status):
    return WORDS.get(status, status)


def brain_label(provider, model):
    return f"{provider} · {model}" if model else provider


# --------------------------------------------------------------------------
# Who runs
# --------------------------------------------------------------------------

COMMUNITY = ("pollinations",)       # free, keyless, run by strangers: never picked for you, only when you name it


def usable_brains(cfg):
    """[(provider, model)] a race may use without being told: the brain in use, then the others YOU set up (a
    signed-in subscription, a key you entered, a local server). Your project never goes to a provider you
    didn't choose, and `fallbacks: false` means the brain in use is the only one."""
    from . import lifeline
    cur = (cfg.get("provider") or "", cfg.get("model") or "")
    out = [cur] if cur[0] else []
    try:
        for p, m in lifeline.ladder(cfg, exclude=(cur[0],)):
            if p not in COMMUNITY and (p, m or "") not in out:
                out.append((p, m or ""))
    except Exception:
        pass
    return out


def parse_brains(cfg, text):
    from .config import normalize_model
    out = []
    for tok in str(text).split(","):
        tok = tok.strip()
        if not tok:
            continue
        p, _, m = tok.partition(":")
        p = ALIASES.get(p.strip().lower(), p.strip().lower())
        if p not in PROVIDERS:
            have = ", ".join(b[0] for b in usable_brains(cfg)) or "none found"
            raise FleetError(f"'{tok}' isn't a brain CHODE knows. Usable here: {have}\n"
                             "  (examples: --with claude,codex · --with anthropic:claude-opus-5-5,pollinations)")
        out.append((p, normalize_model(p, m.strip()) if m.strip() else ""))
    if not out:
        raise FleetError("--with needs at least one brain, e.g. --with claude,codex")
    return out


def pick_entries(cfg, task, n=None, with_=None, mode=None):
    """One entry per runner. Different brains when the machine has them; the same brain with different
    approaches when it doesn't."""
    fcfg = cfg.get("fleet") or {}
    cap = max(1, int(fcfg.get("max_runners", 6) or 6))
    if with_:
        brains = parse_brains(cfg, with_)
        if n and n > len(brains):
            brains = (brains * n)[:n]
    else:
        pool = usable_brains(cfg)
        if not pool:
            raise FleetError("no brain is set up yet — run `chode fix` first")
        want = n or min(int(fcfg.get("runners", 3) or 3), max(2, len(pool)))
        brains = pool[:want]
        while len(brains) < want:
            brains.append(pool[len(brains) % len(pool)])
    if len(brains) > cap:
        raise FleetError(f"{len(brains)} runners is more than the limit of {cap} (fleet.max_runners in the config)")
    mode = mode or cfg.get("mode", "ask")
    if mode == "plan":
        raise FleetError("plan mode is read-only, so a runner couldn't change anything. Switch first: /mode ask")
    if mode == "ask":
        mode = "edits"          # a runner edits its own copy freely; any command it wants to run still asks you
    seen, entries = {}, []
    for p, m in brains:
        seen[(p, m)] = seen.get((p, m), 0) + 1
    used = {}
    for p, m in brains:
        used[(p, m)] = used.get((p, m), 0) + 1
        hint = HINTS[(used[(p, m)] - 1) % len(HINTS)] if seen[(p, m)] > 1 else ""
        entries.append({"task": task, "provider": p, "model": m, "mode": mode, "hint": hint})
    return entries


def start(cfg, task, kind="race", n=None, with_=None, mode=None, cwd=None, overrides=None, check=None):
    """Snapshot the project, make the copies, start the runners. Returns the Run."""
    task = (task or "").strip()
    if not task:
        raise FleetError(f"what should they do? e.g. chode {kind} \"add a dark mode toggle\"")
    entries = pick_entries(cfg, task, n=1 if kind == "side" and not with_ else n, with_=with_, mode=mode)
    if kind == "side":
        entries = entries[:1]
    for e in entries:
        e["overrides"] = overrides or {}
    fcfg = cfg.get("fleet") or {}
    run = fleet.new_run(entries, kind=kind, cwd=cwd, label=task.splitlines()[0][:120],
                        setup=fcfg.get("setup") or "", copy=tuple(fcfg.get("copy") or fleet.COPY_IGNORED))
    if check:
        run.meta["check"] = check       # stored with the run, so any window that watches it runs the same check
        fleet._write_json(run.dir / "run.json", run.meta)
    run.start_all()
    return run


# --------------------------------------------------------------------------
# Checks: the same command in every runner's copy, so "which one works" is a fact
# --------------------------------------------------------------------------

_checking = {}


def check_of(run, n):
    return fleet._read_json(run.dir / str(n) / "check.json")


def run_check(run, n, cmd, cfg=None, timeout=CHECK_TIMEOUT):
    """Run `cmd` in runner n's copy and record {cmd, code, secs, tail} in its folder."""
    from .tools import shell_argv
    sp = run.spec(n)
    t0 = time.time()
    try:
        _kind, argv, via_shell = shell_argv(cmd, (cfg or {}).get("shell", "auto"))
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        p = subprocess.run(argv, shell=via_shell, cwd=sp["cwd"], capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=timeout, encoding="utf-8", errors="replace", **kw)
        res = {"cmd": cmd, "code": p.returncode, "tail": ((p.stdout or "") + (p.stderr or ""))[-2000:]}
    except subprocess.TimeoutExpired:
        res = {"cmd": cmd, "code": -1, "tail": f"timed out after {timeout}s"}
    except Exception as e:
        res = {"cmd": cmd, "code": -1, "tail": f"could not run: {e}"}
    res["secs"] = round(time.time() - t0, 1)
    fleet._write_json(run.dir / str(n) / "check.json", res)
    return res


def start_checks(run, cmd, cfg=None):
    """Kick off the check for every runner that just finished. Returns True while any is still running."""
    for n in run.numbers():
        key = (str(run.dir), n)
        if run.state(n)["status"] == "done" and run.worktree(n) and not check_of(run, n) and key not in _checking:
            t = threading.Thread(target=lambda n=n, key=key: (run_check(run, n, cmd, cfg), _checking.pop(key, None)), daemon=True)
            _checking[key] = t
            t.start()
    return any(k[0] == str(run.dir) for k in _checking)


# --------------------------------------------------------------------------
# Drawing
# --------------------------------------------------------------------------

def _clock(secs):
    secs = int(secs or 0)
    return f"{secs // 3600}:{secs % 3600 // 60:02d}:{secs % 60:02d}" if secs >= 3600 else f"{secs // 60}:{secs % 60:02d}"


def _row_status(run, r):
    if r["status"] == "done" and (str(run.dir), r["n"]) in _checking:
        return "checking"
    return r["status"]


def rows_of(run):
    out = []
    for r in run.summaries():
        r = dict(r)
        r["status"] = _row_status(run, r)
        r["word"] = word(r["status"])
        r["check"] = check_of(run, r["n"])
        out.append(r)
    return out


def table(run, rows=None, width=None):
    """The board as plain lines (no wrapping: each line fits the terminal)."""
    rows = rows if rows is not None else rows_of(run)
    width = max(60, (width or term_width()) - 1)
    kind = "side task" if run.meta.get("kind") == "side" else "race"
    head = f"  {kind} {run.id} · {run.meta.get('task', '')}"
    lines = [head[:width], "  " + "─" * (width - 2)]
    brain_w = min(30, max([len(brain_label(r["provider"], r["model"])) for r in rows] + [8]))
    for r in rows:
        files = f"{r['files']} file{'' if r['files'] == 1 else 's'} +{r['added']} −{r['deleted']}" if r["files"] else "no changes"
        if not r["files"] and r.get("hidden"):
            files = "only ignored files"        # it did something, just nothing a diff can show (see hidden_note)
        if r.get("unread"):
            files = "changes unreadable"
        if r["gone"]:
            files = "copy cleared"
        if r.get("unread") and r["status"] not in LIVE:
            note = "could not read its changes: " + r["unread"]
        elif r["status"] == "waiting" and r.get("waiting"):
            note = "wants: " + r["waiting"].get("summary", "")
        elif r["status"] == "failed":
            note = r["error"] or "failed"
        elif r["status"] == "lost":
            note = "stopped reporting (was its window closed?) — /runs tell or /runs drop"
        elif r["status"] in ("done", "checking") and r.get("check"):
            c = r["check"]
            note = (f"check passed ({c['secs']}s)" if c["code"] == 0 else f"check FAILED (exit {c['code']})")
        elif r["status"] == "checking":
            note = "running the check…"
        else:
            note = r["last"] or ""
        kept = " ✓kept" if r["kept"] else ""
        text = f"  {r['n']:>2}  {brain_label(r['provider'], r['model'])[:brain_w]:<{brain_w}}  {r['word']:<9} {_clock(r['elapsed']):>7}  {files:<22}{kept} {' '.join(note.split())}"
        text = text[:width]
        paint = _PAINT.get(r["word"], lambda s: s)
        lines.append(text.replace(r["word"], paint(r["word"]), 1))
    lines.append("  " + "─" * (width - 2))
    return lines


class _Screen:
    """Redraws a block of lines in place on a real terminal; prints only what changed anywhere else."""

    def __init__(self, out=None):
        self.out = out or sys.stdout
        self.tty = bool(getattr(self.out, "isatty", lambda: False)()) and os.environ.get("TERM") != "dumb"
        self.drawn = 0
        self.last = {}

    def draw(self, lines, rows):
        if self.tty:
            if self.drawn:
                self.out.write(f"\033[{self.drawn}A\033[J")
            self.out.write("\n".join(lines) + "\n")
            self.drawn = len(lines)
        else:
            for r in rows:
                sig = (r["word"], r["files"])
                if self.last.get(r["n"]) != sig:
                    self.last[r["n"]] = sig
                    self.out.write(f"  runner {r['n']} ({brain_label(r['provider'], r['model'])}): {r['word']}"
                                   + (f" · {r['files']} file(s) +{r['added']} −{r['deleted']}" if r["files"] else "") + "\n")
        self.out.flush()

    def release(self):
        """What comes next is printed below the board, not over it."""
        self.drawn = 0


# --------------------------------------------------------------------------
# The board loop
# --------------------------------------------------------------------------

def _pending_event(run, n, rid):
    for ev in reversed(run.events(n)[0]):
        if ev.get("id") == rid and ev.get("kind") in ("permission", "question"):
            return ev
    return None


def ask_human(run, r, ui=None):
    """Show one runner's request in this terminal and send the answer back. Returns the answer."""
    from .permissions import colorize_diff
    from .ui import TerminalUI
    ui = ui or TerminalUI()
    w = r["waiting"]
    ev = _pending_event(run, r["n"], w["id"]) or {"kind": w.get("kind"), "question": w.get("summary", ""), "name": "?", "describe": w.get("summary", "")}
    print(f"\n  {bold('runner ' + str(r['n']))} {dim('(' + brain_label(r['provider'], r['model']) + ')')} is waiting for you:")
    if ev["kind"] == "question":
        ans = ui.ask_user(ev.get("question", ""))
    else:
        args = ev.get("args") or {}
        shown = colorize_diff(ev["diff"]) if ev.get("diff") else ""        # computed by the runner, in its own copy
        got = ui.ask_permission({"name": ev.get("name", "?"), "args": args, "describe": ev.get("describe", ""), "diff": shown,
                                 "outside": ev.get("outside"), "danger": ev.get("danger"), "sensitive": ev.get("sensitive"),
                                 "can_prefix": ev.get("can_prefix"), "prefix_word": ev.get("prefix_word")})
        ans = ("yes" if got == "y" else "n") if ev.get("danger") else got
    run.answer(r["n"], w["id"], ans)
    return ans


def watch(run, cfg=None, interactive=True, check=None, out=None):
    """Follow a run until every runner has finished (or the user leaves). Returns 'finished' | 'left' | 'stopped'."""
    screen = _Screen(out)
    answered = set()
    check = check or run.meta.get("check") or None
    bell = bool((cfg or {}).get("fleet", {}).get("notify", True)) and screen.tty
    while True:
        try:
            checking = start_checks(run, check, cfg) if check else False
            rows = rows_of(run)
            screen.draw(table(run, rows), rows)
            ask = [r for r in rows if r["status"] == "waiting" and r.get("waiting") and r["waiting"]["id"] not in answered]
            if ask:
                r = ask[0]
                answered.add(r["waiting"]["id"])
                if interactive:
                    if bell:
                        sys.stdout.write("\a")
                    screen.release()
                    ask_human(run, r)
                else:           # nobody to ask: say no, exactly like a headless `chode -p`
                    run.answer(r["n"], r["waiting"]["id"], "n")
                    print(f"  runner {r['n']} wanted: {r['waiting'].get('summary', '')} — denied (nobody is watching; use --mode yolo to allow)",
                          file=sys.stderr)
                continue
            if not checking and not any(r["status"] in LIVE or r["status"] == "queued" for r in rows):
                screen.release()
                if bell:
                    sys.stdout.write("\a")
                return "finished"
            time.sleep(0.5)
        except KeyboardInterrupt:
            screen.release()
            if not interactive:
                run_stop(run)
                return "stopped"
            where = " (closing this window stops them)" if os.name == "nt" else ""
            try:
                ans = input(f"\n  the runners are still working. [b]ack to the board · [l]eave them working{where} · [s]top them › ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                ans = "l"
            if ans.startswith("s"):
                run_stop(run)
                print(dim("  stopped. Their work so far is still there: /runs"))
                return "stopped"
            if ans.startswith("b"):
                continue
            print(dim("  left them working. Look again any time: /runs  (or `chode runs`)"))
            return "left"


def run_stop(run, n=None):
    return [i for i in ([n] if n else run.numbers()) if run.stop(i)]


# --------------------------------------------------------------------------
# Results, keep, drop
# --------------------------------------------------------------------------

def hidden_note(r):
    """One sentence about what a runner left that its diff can't show, or ''."""
    un = r.get("unseen") or {}
    files, repos = un.get("files") or [], un.get("repos") or []
    total = max(len(files) + len(repos), r.get("hidden") or 0)
    bits = []
    if files:
        more = total - len(repos) - min(len(files), 6)
        bits.append("files your ignore rules hide: " + ", ".join(files[:6]) + (f" … and {more} more" if more > 0 else ""))
    if repos:
        bits.append("folders that are git repositories of their own: " + ", ".join(repos[:4]))
    return "; ".join(bits)


def results(run, rows=None):
    """What each runner said it did, under the table."""
    rows = rows if rows is not None else rows_of(run)
    out = []
    for r in rows:
        said = [ln for ln in (r["final"] or "").strip().splitlines() if ln.strip()][:5]
        if r["status"] == "failed":
            said = [r["error"] or "failed"] + said[:2]
        if said:
            out.append(f"  {bold(str(r['n']))} {dim(brain_label(r['provider'], r['model']))}")
            out += ["     " + ln[:term_width() - 6] for ln in said]
        if hidden_note(r) and not r["gone"]:
            out.append(yellow(f"     runner {r['n']} also changed things a diff can't show — {hidden_note(r)}"))
            out.append(dim(f"     a keep does not bring those over. They are in {run.worktree(r['n'])}"))
        if r.get("check") and r["check"]["code"] != 0:
            tail = [ln for ln in r["check"]["tail"].strip().splitlines() if ln.strip()][-3:]
            out += [red(f"     check failed: {r['check']['cmd']}")] + ["       " + ln[:term_width() - 8] for ln in tail]
    return out


def keep(run, n):
    """Land runner n's work in the project and clear the run away. Returns lines to show."""
    if n not in run.numbers():
        return [red(f"  ✗ there is no runner {n} in this run ({', '.join(map(str, run.numbers()))})")]
    try:
        r = run.keep(n)
    except FleetError as e:
        return [red(f"  ✗ {e}")]
    if not r["ok"]:
        if r["conflicts"]:
            return [red("  ✗ nothing was changed."),
                    f"    You edited {'this file' if len(r['conflicts']) == 1 else 'these files'} after the run started, and runner {n} changed the same lines:",
                    *[f"      {p}" for p in r["conflicts"][:12]],
                    "    Set your own edits to them aside (or commit them and run the race again from there), then keep again.",
                    dim(f"    To see what the runner did to them: /runs diff {n}")]
        if r.get("partial"):
            return [red(f"  ✗ the keep failed part-way: {r['error']}")]
        return [red(f"  ✗ nothing was changed: {r['error']}"), dim("    close whatever has that file open, then keep again")]
    changed = r["applied"] + r["merged"]
    lines = [green(f"  ✓ kept runner {n}") + f": {len(changed)} file{'' if len(changed) == 1 else 's'} changed in {run.base.root}"]
    if changed:
        lines.append("    " + ", ".join(changed[:8]) + (f" … and {len(changed) - 8} more" if len(changed) > 8 else ""))
    if r["merged"]:
        lines.append(f"    merged with your own edits: {', '.join(r['merged'][:6])}")
    if not changed:
        lines[0] = dim(f"  runner {n} changed nothing that isn't already in your files")
    try:
        left = hidden_note({"unseen": run.unseen(n)})
    except FleetError:
        left = ""
    parked = [p for p in run.drop_all() if p]
    lines.append(dim("    undo: /runs undo" + (f"   ·   the runners' full diffs are parked for {fleet.TRASH_DAYS} days in {Path(parked[0]).parent}" if parked else "")))
    if left:
        lines.append(yellow(f"    NOT brought over — {left}"))
        lines.append(dim(f"    they are parked with the diffs: {run.dir.parent / 'trash' / f'{run.id}-{n}.files'}"))
    lines += [yellow(f"    {why}") for _n, why in getattr(run, "undropped", [])]
    return lines


def drop(run, which="all", force=False):
    if which == "all":
        run.clear_orphans()
        ns = [n for n in run.numbers() if run.worktree(n)]
    else:
        ns = [int(which)] if str(which).isdigit() and int(which) in run.numbers() else []
        if not ns:
            return [red(f"  ✗ there is no runner {which} in this run")]
    if not ns:
        return [dim("  nothing left to drop in this run")]
    done, kept, lines = [], [], []
    for n in ns:
        try:
            p = run.drop(n, force=force)
            done.append(n)
            if p:
                kept.append(p)
        except FleetError as e:
            lines.append(red(f"  ✗ {e}"))
    for n, what in getattr(run, "unparked", []):
        lines.append(yellow(f"  runner {n}: {what} were deleted with its copy, not parked (over the trash limit; you said --yes)"))
    run.unparked = []
    if done:
        lines.insert(0, f"  dropped runner{'s' if len(done) != 1 else ''} {', '.join(map(str, done))}" +
                     (dim(f" — parked for {fleet.TRASH_DAYS} days: {Path(kept[0]).parent}") if kept else dim(" (nothing had been changed)")))
    return lines


def undo(run):
    try:
        r = run.undo()
    except FleetError as e:
        return [red(f"  ✗ {e}")]
    if not r["ok"]:
        return [dim("  nothing to undo in this run")]
    lines = [green(f"  ✓ put back {len(r['restored'])} file{'' if len(r['restored']) == 1 else 's'}")]
    if r["skipped"]:
        lines += [yellow("    left alone, because you edited them after the keep:")] + [f"      {p}" for p in r["skipped"][:12]]
    return lines


def show_diff(run, n, limit=400):
    from .permissions import colorize_diff
    try:
        d = run.diff(n)
    except FleetError as e:
        return [red(f"  ✗ {e}")]
    if not d.strip():
        return [dim(f"  runner {n} changed nothing")]
    body = d.splitlines()
    out = colorize_diff("\n".join(body[:limit])).splitlines() if sys.stdout.isatty() else body[:limit]
    if len(body) > limit:
        out.append(dim(f"  … {len(body) - limit} more lines — the whole thing: chode runs diff {n} > runner{n}.diff"))
    return out


def decide(run, cfg=None, check=None):
    """After a run: show what happened and let the user keep one, look, send one back, or decide later."""
    rows = rows_of(run)
    for ln in results(run, rows):
        print(ln)
    ok = [r["n"] for r in rows if r["files"] and not r["gone"]]
    blind = [r for r in rows if r.get("unread") and not r["gone"]]
    hidden = [r for r in rows if r.get("hidden") and not r["gone"]]
    for r in blind:
        print(red(f"  ✗ runner {r['n']}: could not read what it changed ({r['unread']})"))
        print(dim(f"    its copy is untouched: {run.worktree(r['n'])}"))
    if not ok:
        if blind or hidden:     # never clear away a copy that could not be read, or that holds work a diff can't show
            if hidden:
                print(dim("  nothing a keep could bring over. The copies above stay until you say: "
                          "chode runs drop all   (parks those files in the trash first)"))
            return None
        print(dim("  no runner changed anything, so there is nothing to keep.") if all(r["status"] != "failed" for r in rows)
              else dim("  nothing to keep. `chode why` explains a failed brain."))
        for ln in drop(run, "all"):
            print(ln)
        return None
    if not sys.stdin.isatty():
        print(dim(f"  keep one with: chode runs keep <n>   ·   drop them all: chode runs drop all"))
        return None
    best = [r["n"] for r in rows if r["n"] in ok and r.get("check") and r["check"]["code"] == 0]
    hint = f" (passed the check: {', '.join(map(str, best))})" if best else ""
    print(f"\n  keep which one?{hint}   {dim('number = keep it · d2 = see runner 2s diff · t2 <message> = send it back to work · x = drop them all · enter = decide later')}")
    while True:
        try:
            ans = input("  › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            ans = ""
        if not ans:
            print(dim("  later, then: /runs keep <n> · /runs drop all   (the runners' copies wait for you)"))
            return None
        low = ans.lower()
        if low.isdigit():
            for ln in keep(run, int(low)):
                print(ln)
            if run.meta.get("kept"):
                return int(low)
        elif low[0] == "d" and low[1:].strip().isdigit():
            for ln in show_diff(run, int(low[1:])):
                print(ln)
        elif low[0] == "t" and low[1:].split(None, 1)[0:1] and low[1:].split(None, 1)[0].isdigit():
            n, _, msg = ans[1:].strip().partition(" ")
            if not msg.strip():
                print(dim(f"  say what it should do, e.g. t{n} also handle the empty case"))
                continue
            try:
                run.tell(int(n), msg.strip())
            except FleetError as e:
                print(red(f"  ✗ {e}"))
                continue
            if watch(run, cfg, check=check) == "finished":
                return decide(run, cfg, check)
            return None
        elif low in ("x", "drop"):
            for ln in drop(run, "all"):
                print(ln)
            return None
        else:
            print(dim("  a runner's number, d<n>, t<n> <message>, x, or just enter"))


# --------------------------------------------------------------------------
# Listing
# --------------------------------------------------------------------------

def _mb(n):
    return f"{n / 1e6:.0f} MB" if n >= 1e6 else f"{max(1, n // 1000)} KB"


def overview(cwd=None):
    """[{id, kind, task, created, runners:[summary], disk}] for this project, newest first."""
    out = []
    for run in fleet.list_runs(cwd):
        rows = rows_of(run)
        disk = sum(fleet.folder_size(run.worktree(r["n"])) for r in rows if not r["gone"])
        out.append({"id": run.id, "kind": run.meta.get("kind", "race"), "task": run.meta.get("task", ""),
                    "created": run.meta.get("created", 0), "kept": run.meta.get("kept"), "runners": rows, "disk": disk,
                    "can_undo": (run.dir / "undo" / "manifest.json").exists()})
    return out


def attention(cwd=None):
    """(needs_you, working, finished-and-undecided) counts for this project — cheap enough to call before a prompt."""
    need = work = done = 0
    for run in fleet.list_runs(cwd):
        for n in run.numbers():
            if not run.worktree(n):
                continue
            s = run.state(n)["status"]
            need += s == "waiting"
            work += s in ("queued", "starting", "working")
            done += s in ("done", "failed", "stopped", "lost")
    return need, work, done


def print_runs(cwd=None):
    ov = overview(cwd)
    if not ov:
        print(dim("  no runs in this project yet.  chode race \"<task>\" starts one; chode side \"<task>\" runs one in the background."))
        return
    total = 0
    for o in ov:
        live = [r for r in o["runners"] if not r["gone"]]
        if not live and not o["can_undo"]:
            continue
        total += o["disk"]
        run = fleet.find_run(cwd, o["id"])
        for ln in table(run, o["runners"]):
            print(ln)
        extra = []
        if o["kept"]:
            extra.append(f"runner {o['kept']} was kept" + (" — /runs undo puts your files back" if o["can_undo"] else ""))
        elif fleet.unfinished_keep(run.dir / "undo"):
            extra.append("a keep was cut off part-way — /runs undo puts your files back the way they were")
        if o["disk"]:
            extra.append(f"copies use {_mb(o['disk'])}")
        if extra:
            print(dim("  " + " · ".join(extra)))
    if total:
        print(dim(f"\n  keep one: /runs keep <n>   ·   see its changes: /runs diff <n>   ·   free the {_mb(total)}: /runs drop all"))
    elif not any(any(not r["gone"] for r in o["runners"]) or o["can_undo"] for o in ov):
        print(dim("  nothing running and nothing waiting. Finished runs are cleared away once you keep or drop them."))


# --------------------------------------------------------------------------
# Command handlers (shared by `chode race|side|runs` and /race /side /runs)
# --------------------------------------------------------------------------

def _flags(argv):
    """(words, options) — options: -n N, --with X, --check CMD, --mode M, --run ID, --json, --no-wait"""
    words, opt, i = [], {}, 0
    takes = {"-n": "n", "--runners": "n", "--with": "with", "--check": "check", "--mode": "mode", "--run": "run"}
    while i < len(argv):
        a = argv[i]
        if a in takes and i + 1 < len(argv):
            opt[takes[a]] = argv[i + 1]
            i += 2
        elif a.startswith("--with="):
            opt["with"] = a.split("=", 1)[1]
            i += 1
        elif a in ("--json", "--no-wait", "--yes"):
            opt[a.strip("-").replace("-", "_")] = True
            i += 1
        else:
            words.append(a)
            i += 1
    return words, opt


_LEAD_RX = None


def split_task(text):
    """'-n 2 --with claude,codex --check "pytest -q" add a toggle' → ('add a toggle', {'n': '2', 'with': …, 'check': …}).
    For /race typed in a session. Options come first; everything after them is the task, word for word, so a
    task that talks about `--json` or says "don't" is never mistaken for an option."""
    import re
    global _LEAD_RX
    if _LEAD_RX is None:
        _LEAD_RX = re.compile(r"""\s*(--with|--check|--mode|--runners|-n)(?:=|\s+)(?:"([^"]*)"|'([^']*)'|(\S+))(?=\s|$)""")
    opt = {}
    while True:
        m = _LEAD_RX.match(text)
        if not m:
            break
        opt[{"-n": "n", "--runners": "n"}.get(m.group(1), m.group(1)[2:])] = next(g for g in m.groups()[1:] if g is not None)
        text = text[m.end():]
    return text.strip(), opt


def usage(kind):
    """What `chode race --help` / `chode side --help` print."""
    if kind == "side":
        return ('  chode side [--with a] [--mode M] "<task>"\n'
                "  One runner does the task in the background, in its own private copy, while you keep working.\n"
                "    --with a      which brain (claude, codex, a provider name, provider:model)\n"
                "    --mode M      permission mode for the runner\n"
                "  Look any time with: chode runs")
    return ('  chode race [-n N] [--with a,b] [--check "cmd"] [--mode M] [--json] [--no-wait] "<task>"\n'
            "  Several brains try the same task at once, each in its own private copy. You keep the best.\n"
            "    -n N          how many runners\n"
            "    --with a,b    which brains (claude, codex, a provider name, provider:model)\n"
            '    --check "cmd" a command run in every runner\'s copy, e.g. "pytest -q"\n'
            "    --mode M      permission mode for the runners\n"
            "    --json        print the result for scripts; answers no to every request\n"
            "    --no-wait     start them and come back\n"
            "  Then: chode runs · chode runs diff <n> · chode runs keep <n> · chode runs undo")


_OPTION_WORD = None


def not_a_task(first, kind):
    """`first` is the first word of what was typed as the task. Returns None when it can start a task, else
    (is_help, text to show). `--help`, or a mistyped option such as `--chekc`, must never start runners: that
    would send the project to a model and spend the user's quota on a task nobody meant."""
    import re
    global _OPTION_WORD
    if _OPTION_WORD is None:
        _OPTION_WORD = re.compile(r"-{1,2}[A-Za-z?][\w-]*(=\S*)?$")
    if first in ("-h", "--help", "-?"):
        return True, usage(kind)
    if _OPTION_WORD.match(first or ""):
        return False, (f"{first.split('=')[0]} is not an option of {kind}, or it is missing its value. Nothing was started.\n"
                       f"{usage(kind)}\n  If the task itself starts with {first.split('=')[0]}, put a word in front of it.")
    return None


def start_notes(run, rows):
    """Things worth knowing before the runners get going (also shown by the Deck)."""
    out = []
    shared = sorted({r["provider"] for r in rows if r["provider"] in COMMUNITY})
    if shared:
        out.append(yellow(f"     heads-up: {', '.join(shared)} is the free community model, run by volunteers. The task and the files "
                          "a runner reads go to that public service. `chode fix` sets up a brain of your own."))
    nested = run.meta.get("nested") or []
    if nested:
        out.append(yellow(f"     heads-up: {', '.join(nested[:4])}{' …' if len(nested) > 4 else ''} "
                          f"{'is a git repository' if len(nested) == 1 else 'are git repositories'} of "
                          f"{'its' if len(nested) == 1 else 'their'} own, so runners get "
                          f"{'it' if len(nested) == 1 else 'them'} as an empty folder and can't change what's inside."))
    return out


def cmd_race(cfg, argv, kind="race", overrides=None, interactive=None):
    """`chode race …` / `chode side …`. Returns the Run, or None when it could not start."""
    words, opt = _flags(argv)
    no = not_a_task(words[0], kind) if words else None      # a quoted task is one word with spaces: never matched
    if no:
        print(no[1] if no[0] else red("  ✗ " + no[1]))
        return None
    interactive = sys.stdin.isatty() and sys.stdout.isatty() if interactive is None else interactive
    try:
        n = int(opt["n"]) if opt.get("n") else None
        check = (opt.get("check") or (cfg.get("fleet") or {}).get("check") or None) if kind == "race" else None
        run = start(cfg, " ".join(words), kind=kind, n=n, with_=opt.get("with"), mode=opt.get("mode"), overrides=overrides, check=check)
    except (FleetError, ValueError) as e:
        print(red(f"  ✗ {e}"))
        return None
    rows = run.summaries(with_changes=False)
    paid = [r for r in rows if PROVIDERS.get(r["provider"], ("",))[0] != "plan" and r["provider"] not in ("pollinations", "ollama", "lmstudio", "local")]
    if not opt.get("json"):
        who = ", ".join(brain_label(r["provider"], r["model"]) for r in rows)
        print(f"  🥫 {'side task' if kind == 'side' else 'race'} {bold(run.id)}: {len(rows)} runner{'' if len(rows) == 1 else 's'} ({who}), each in its own copy of {run.base.root.name}")
        if len(paid) > 1:
            print(dim(f"     {len(paid)} of them use a paid API key, so this costs about {len(paid)}× one run"))
        for ln in start_notes(run, rows):
            print(ln)
    if kind == "side" or opt.get("no_wait"):
        if not opt.get("json"):
            print(dim("     it works in the background. Look any time: /runs   (or `chode runs`)"))
        else:
            print(json.dumps({"run": run.id, "runners": rows}))
        return run
    end = watch(run, cfg, interactive=interactive and not opt.get("json"), check=check)
    if opt.get("json"):
        print(json.dumps({"run": run.id, "ended": end, "runners": rows_of(run)}))
    elif end == "finished":
        decide(run, cfg, check)
    return run


def cmd_runs(cfg, argv, cwd=None):
    """`chode runs [board|diff n|keep n|drop n|all|tell n msg|stop [n]|undo|clean|trash] [--run ID] [--json]`"""
    words, opt = _flags(argv)
    if words and words[0] in ("-h", "--help", "-?", "help"):
        print("  chode runs                 what is running, what is waiting for you, what each changed\n"
              "  chode runs board           the live board\n"
              "  chode runs diff <n>        what runner n changed\n"
              "  chode runs keep <n>        bring runner n's work into your project\n"
              "  chode runs undo            take the last keep back out\n"
              '  chode runs tell <n> "msg"  send runner n on with more instructions\n'
              "  chode runs stop [n]        stop one runner, or all of them\n"
              "  chode runs drop <n>|all    remove a runner's copy (its work is parked for 14 days first)\n"
              "  chode runs clean           clear away finished runs\n"
              "  chode runs trash           list parked work\n"
              "  options: --run ID · --json · --yes")
        return
    sub = words[0].lower() if words else "list"
    if sub in ("list", "ls") or (not words):
        if opt.get("json"):
            print(json.dumps(overview(cwd)))
        else:
            print_runs(cwd)
        return
    if sub == "trash":
        home = fleet.runs_home(cwd)
        files = sorted(list(home.glob("trash/*.patch")) + list(home.glob("trash/*.files")), key=lambda f: f.stat().st_mtime, reverse=True)
        if not files:
            print(dim("  the trash is empty"))
        for f in files[:30]:
            age = (time.time() - f.stat().st_mtime) / 86400
            if f.is_dir():
                print(f"  {f.name:<28} {_mb(fleet.folder_size(f)):>8}   {age:.0f}d old   {dim('ignored files a diff could not carry: copy them back from ' + str(f))}")
            else:
                print(f"  {f.name:<28} {_mb(f.stat().st_size):>8}   {age:.0f}d old   {dim('bring it back: git apply ' + str(f))}")
        return
    if sub == "clean":
        todo = [(r, n) for r in fleet.list_runs(cwd) for n in r.numbers() if r.worktree(n) and r.state(n)["status"] not in LIVE]
        if not todo:
            print(dim("  nothing to clean: no finished runner has a copy left"))
            return
        for r, n in todo:
            print(f"  {r.id} runner {n}: {word(r.state(n)['status'])}, {_mb(fleet.folder_size(r.worktree(n)))}")
        if not opt.get("yes"):
            from .ui import yesno
            if not sys.stdin.isatty() or not yesno(f"remove these {len(todo)} copies? (each diff is parked in the trash first)", True):
                print(dim("  left as they are (add --yes to skip this question)"))
                return
        done = 0
        for r, n in todo:                       # one that can't be parked must not stop the rest
            try:
                r.drop(n)
                done += 1
            except (FleetError, OSError) as e:
                print(red(f"  ✗ {e}"))
        if done:
            print(green(f"  ✓ removed {done} cop{'y' if done == 1 else 'ies'}; what {'it' if done == 1 else 'they'} changed is parked for {fleet.TRASH_DAYS} days (chode runs trash)"))
        return
    run = fleet.find_run(cwd, opt.get("run"))
    if not run:
        print(red(f"  ✗ no run {opt['run']} here" if opt.get("run") else "  ✗ no runs in this project yet"))
        return
    arg = words[1] if len(words) > 1 else ""
    if sub in ("board", "watch"):
        check = opt.get("check") or (cfg.get("fleet") or {}).get("check") or None
        if watch(run, cfg, check=check) == "finished":
            decide(run, cfg, check)
    elif sub == "diff":
        ns = [int(arg)] if arg.isdigit() else [n for n in run.numbers() if run.worktree(n)]
        for n in ns:
            if len(ns) > 1:
                print(bold(f"\n── runner {n} ──"))
            for ln in show_diff(run, n, limit=10**9 if not sys.stdout.isatty() else 400):
                print(ln)
    elif sub == "keep":
        if not arg.isdigit():
            print(red("  ✗ which runner? e.g. /runs keep 2"))
            return
        for ln in keep(run, int(arg)):
            print(ln)
    elif sub == "drop":
        for ln in drop(run, arg or "all", force=bool(opt.get("yes"))):
            print(ln)
    elif sub == "undo":
        for ln in undo(run):
            print(ln)
    elif sub == "stop":
        stopped = run_stop(run, int(arg) if arg.isdigit() else None)
        print(f"  stopped runner{'s' if len(stopped) != 1 else ''} {', '.join(map(str, stopped))}" if stopped else dim("  nothing was running"))
    elif sub == "tell":
        msg = " ".join(words[2:]).strip()
        if not arg.isdigit() or not msg:
            print(red("  ✗ usage: /runs tell <n> <what it should do next>"))
            return
        try:
            run.tell(int(arg), msg)
        except FleetError as e:
            print(red(f"  ✗ {e}"))
            return
        print(dim(f"  runner {arg} is back at work. /runs board to watch"))
    else:
        print(red(f"  ✗ /runs {sub}? Try: /runs · /runs board · /runs diff 2 · /runs keep 2 · /runs drop all · /runs tell 2 <message> · /runs stop · /runs undo · /runs clean · /runs trash"))
