"""The fleet: several CHODE agents at once, each in its own copy of the project.

Every runner works in a private copy made from a snapshot of the folder exactly as it is right now — uncommitted
and untracked files included — so nothing it does touches your files until you say `keep`.

  * In a git repo the snapshot is a commit made with a throwaway index: your index, HEAD, stash and branches
    are never touched, and no branch is created (one hidden ref per runner keeps the snapshot alive).
  * In a plain folder a shadow repository under ~/.chode holds the snapshots; the project gets no `.git`.

`keep` replaces a file of yours only where it is still what the runner started from; a file you changed in the
meantime is merged line by line, and if that can't be done cleanly nothing at all is written. It can be undone.
`drop` parks the runner's whole diff in a trash folder before its copy goes away.
"""
import json
import os
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from .paths import CONFIG_DIR, SKIP_DIRS
from .session import project_key

FLEET_DIR = CONFIG_DIR / "fleet"
WT_DIR = CONFIG_DIR / "wt"                      # runners' copies; short on purpose: Windows paths have a length limit
TRASH_DAYS = 14

# CHODE's own scratch files: never part of a snapshot, a diff or a keep
NOISE = (".chode/index.json", ".chode/index.vec")
# kept out of a plain folder's shadow repository (a git repo uses its own .gitignore)
SHADOW_EXCLUDES = sorted(d + "/" for d in SKIP_DIRS if d != ".chode") + [
    ".env", ".env.*", "*.pyc", ".DS_Store", "Thumbs.db"]
# ignored files a runner still needs to do its job: copied into each copy, never into a snapshot
COPY_IGNORED = (".env", ".env.local", ".chode")
PLAIN_MAX_FILES, PLAIN_MAX_MB = 20000, 500

NO_GIT = ("this needs git, and git isn't installed (or isn't on PATH).\n"
          "  Windows: winget install --id Git.Git   ·   macOS: xcode-select --install   ·   Linux: sudo apt install git\n"
          "  then open a NEW terminal")


class FleetError(RuntimeError):
    """Something the user can act on; the message is written for them."""


def have_git():
    return bool(shutil.which("git"))


def _git(args, cwd, git_dir=None, work_tree=None, env=None, check=True, timeout=120, stdin_text=None):
    """Run git; return stdout without the trailing newline. Raises FleetError (with git's own words) when it fails."""
    cmd = ["git"]
    if git_dir:
        cmd += ["--git-dir", str(git_dir)]
    if work_tree:
        cmd += ["--work-tree", str(work_tree)]
    cmd += ["-c", "core.quotepath=off", "-c", "advice.addEmbeddedRepo=false"] + [str(a) for a in args]
    e = dict(os.environ)
    e.update(env or {})
    e["GIT_TERMINAL_PROMPT"] = "0"
    e.pop("GIT_DIR", None)
    e.pop("GIT_WORK_TREE", None)
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000        # CREATE_NO_WINDOW: no console flash when the Deck runs this
    try:
        p = subprocess.run(cmd, cwd=str(cwd), env=e, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=timeout, input=stdin_text, stdin=None if stdin_text is not None else subprocess.DEVNULL, **kw)
    except FileNotFoundError:
        raise FleetError(NO_GIT)
    except subprocess.TimeoutExpired:
        raise FleetError(f"git {args[0]} took longer than {timeout}s in {cwd}")
    if check and p.returncode != 0:
        raise FleetError(f"git {args[0]} failed: {(p.stderr or p.stdout).strip()[:400]}")
    return p.stdout.rstrip("\n") if p.returncode == 0 else ""


class Base:
    """What runners start from: a commit holding the folder as it was, and where that folder is."""

    def __init__(self, root, prefix, commit, shadow=None):
        self.root = Path(root)                  # top of the snapshot: the repo's top folder, or the plain folder
        self.prefix = prefix                    # where the user was standing inside it ("" or "sub/dir")
        self.commit = commit
        self.shadow = Path(shadow) if shadow else None     # the shadow git dir of a plain folder

    def git(self, args, **kw):
        return _git(args, self.root, git_dir=self.shadow, **kw)

    def to_dict(self):
        return {"root": str(self.root), "prefix": self.prefix, "commit": self.commit,
                "shadow": str(self.shadow) if self.shadow else None}

    @classmethod
    def from_dict(cls, d):
        return cls(d["root"], d.get("prefix", ""), d["commit"], d.get("shadow"))


def _ident_env(cwd, git_dir=None):
    """Snapshot commits need an author; a machine without `git config user.name` still gets one."""
    name = _git(["config", "user.name"], cwd, git_dir=git_dir, check=False) or "CHODE"
    mail = _git(["config", "user.email"], cwd, git_dir=git_dir, check=False) or "chode@localhost"
    return {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": mail, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": mail}


def _tree(cwd, git_dir=None, work_tree=None, seed_index=None):
    """The tree of everything in the folder right now (tracked + untracked − ignored), built in a throwaway
    index so the real one is never touched."""
    d = tempfile.mkdtemp(prefix="chode-idx-")
    idx = os.path.join(d, "index")
    try:
        if seed_index and os.path.isfile(seed_index):
            # Start from the real index so a big repo isn't re-hashed every time. copy2, not copyfile: git decides
            # whether a file "edited in the same second the index was written" needs a content check by comparing
            # against the index file's own timestamp, and a fresh timestamp would make it skip that check.
            shutil.copy2(seed_index, idx)
        env = {"GIT_INDEX_FILE": idx}
        _git(["add", "-A"], cwd, git_dir=git_dir, work_tree=work_tree, env=env, timeout=900)
        # CHODE's own scratch files leave the index again. (Not an exclude pathspec on `add`: git refuses one that
        # points into a folder the project's .gitignore ignores, and `.chode/` usually is ignored.)
        _git(["rm", "-r", "-q", "--cached", "--ignore-unmatch", "--"] + list(NOISE), cwd, git_dir=git_dir,
             work_tree=work_tree, env=env)
        return _git(["write-tree"], cwd, git_dir=git_dir, work_tree=work_tree, env=env)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _index_path(cwd):
    p = _git(["rev-parse", "--git-path", "index"], cwd, check=False)
    return str(p if os.path.isabs(p) else Path(cwd) / p) if p else None


def _plain_guard(root):
    home = Path.home().resolve()
    if root == home or root.parent == root:
        raise FleetError(f"{root} is your whole {'home folder' if root == home else 'drive'}, not a project — "
                         "cd into the project's folder first")
    n = size = 0
    skip = {d for d in SKIP_DIRS if d != ".chode"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [x for x in dirnames if x not in skip]
        for fn in filenames:
            n += 1
            try:
                size += os.path.getsize(os.path.join(dirpath, fn))
            except OSError:
                pass
            if n > PLAIN_MAX_FILES or size > PLAIN_MAX_MB * 1e6:
                raise FleetError(
                    f"{root} holds more than {PLAIN_MAX_FILES:,} files or {PLAIN_MAX_MB} MB and isn't a git repo, so "
                    "copying it for each runner would be slow. Run this inside the project's own folder, or make it a "
                    "git repo (`git init`) with a .gitignore for the big folders")


def snapshot(cwd=None):
    """Freeze the folder as it is right now. Returns a Base. Changes nothing the user can see."""
    cwd = Path(cwd or Path.cwd()).resolve()
    if not have_git():
        raise FleetError(NO_GIT)
    inside = _git(["rev-parse", "--is-inside-work-tree"], cwd, check=False) == "true"
    root = Path(_git(["rev-parse", "--show-toplevel"], cwd)).resolve() if inside else cwd
    if inside and root == Path.home().resolve() and cwd != root:
        inside, root = False, cwd               # a dotfiles repo in $HOME is not this project's repo
    if inside:
        prefix = _git(["rev-parse", "--show-prefix"], cwd).strip("/")
        head = _git(["rev-parse", "-q", "--verify", "HEAD^{commit}"], root, check=False)
        tree = _tree(root, seed_index=_index_path(root))
        if head and _git(["rev-parse", "HEAD^{tree}"], root) == tree:
            return Base(root, prefix, head)     # nothing uncommitted: runners start from HEAD itself
        commit = _git(["commit-tree", tree] + (["-p", head] if head else []) +
                      ["-m", "chode: snapshot of the working folder"], root, env=_ident_env(root))
        return Base(root, prefix, commit)
    _plain_guard(root)
    shadow = FLEET_DIR / project_key(root) / "shadow.git"
    if not (shadow / "HEAD").exists():
        shadow.parent.mkdir(parents=True, exist_ok=True)
        _git(["init", "-q", "--bare", str(shadow)], root)
        (shadow / "info").mkdir(exist_ok=True)
        (shadow / "info" / "exclude").write_text("\n".join(SHADOW_EXCLUDES) + "\n", encoding="utf-8")
    tree = _tree(root, git_dir=shadow, work_tree=root)
    last = _git(["rev-parse", "-q", "--verify", "refs/chode/last^{commit}"], root, git_dir=shadow, check=False)
    if last and _git(["rev-parse", "refs/chode/last^{tree}"], root, git_dir=shadow) == tree:
        return Base(root, "", last, shadow)
    commit = _git(["commit-tree", tree] + (["-p", last] if last else []) + ["-m", "chode: snapshot of the folder"],
                  root, git_dir=shadow, env=_ident_env(root, shadow))
    _git(["update-ref", "refs/chode/last", commit], root, git_dir=shadow)
    return Base(root, "", commit, shadow)


# --------------------------------------------------------------------------
# A runner's copy: its own repository, not a git worktree
#
# Worktrees share one repository: one stash, one set of branches, one config. An agent that runs `git stash pop`
# or `git branch -D` in a worktree reaches into everybody else's work. So each runner gets a private repository
# that only *reads* the project's history (git "alternates"): its stash, branches, index and config are its own,
# it has no remote to push to, and everything it writes stays in its own folder. Removing it is deleting a folder.
# --------------------------------------------------------------------------

_INHERIT = ("core.autocrlf", "core.eol", "core.safecrlf", "core.filemode", "core.ignorecase", "core.symlinks",
            "core.longpaths", "core.precomposeunicode", "user.name", "user.email")


def _ours(path):
    """Only ever delete folders CHODE made, under ~/.chode/wt."""
    p, top = Path(path).resolve(), WT_DIR.resolve()
    if top not in p.parents:
        raise FleetError(f"refusing to remove {p}: it is not one of CHODE's copies")
    return p


def _source_path(base, what):
    p = base.git(["rev-parse", "--git-path", what])
    return Path(p) if os.path.isabs(p) else (base.root / p)


def add_copy(base, path, name, copy=COPY_IGNORED):
    """A private repository at `path` holding the snapshot, ready to work in. `name` labels the hidden ref that
    keeps the snapshot alive in the project's repo. Returns the folder the runner should start in."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    base.git(["update-ref", f"refs/chode/keep/{name}", base.commit])     # not a branch: `git branch` never shows it
    try:
        _git(["init", "-q", "--template=", str(path)], path.parent)      # no template: nobody's hooks come along
        _git(["symbolic-ref", "HEAD", "refs/heads/chode-runner"], path)
        info = path / ".git" / "objects" / "info"
        info.mkdir(parents=True, exist_ok=True)
        (info / "alternates").write_text(_source_path(base, "objects").resolve().as_posix() + "\n", encoding="utf-8")
        for key in _INHERIT:                    # the settings that decide how files look on disk, and who you are
            val = base.git(["config", "--get", key], check=False)
            if val:
                _git(["config", key, val], path)
        src_exclude = _source_path(base, "info/exclude")
        if src_exclude.is_file():               # local ignore rules (and a plain folder's built-in ones)
            (path / ".git" / "info").mkdir(exist_ok=True)
            shutil.copyfile(src_exclude, path / ".git" / "info" / "exclude")
        try:
            _git(["checkout", "-q", "-B", "chode-runner", base.commit], path, timeout=900)
        except FleetError:                      # Git LFS can't fetch without a remote: check out the pointer files
            _git(["checkout", "-q", "-f", "-B", "chode-runner", base.commit], path, timeout=900,
                 env={"GIT_LFS_SKIP_SMUDGE": "1"})
    except BaseException:
        _rmtree(path)
        base.git(["update-ref", "-d", f"refs/chode/keep/{name}"], check=False)
        raise
    for item in copy or ():
        src, dst = base.root / item, path / item
        if dst.exists() or not src.exists():
            continue                            # tracked or untracked-but-snapshotted files are already there
        try:
            if src.is_dir():
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns("index.json"))
            else:
                shutil.copy2(src, dst)
        except OSError:
            pass
    start = path / base.prefix if base.prefix else path
    return start if start.is_dir() else path


def _rmtree(path):
    def _retry(fn, p, exc):
        try:
            os.chmod(p, stat.S_IWRITE)          # Windows: git marks object files read-only
            fn(p)
        except OSError:
            pass
    for _ in range(3):
        if not Path(path).exists():
            return True
        shutil.rmtree(path, onerror=_retry)
        if Path(path).exists():
            time.sleep(0.3)
    return not Path(path).exists()


def remove_copy(base, path, name):
    """Take a runner's copy away. The caller parks its diff first (see `park`)."""
    path = _ours(path)
    gone = _rmtree(path)
    base.git(["update-ref", "-d", f"refs/chode/keep/{name}"], check=False)
    return gone


def folder_size(path):
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for fn in files:
            try:
                total += os.lstat(os.path.join(dirpath, fn)).st_size
            except OSError:
                pass
    return total


# --------------------------------------------------------------------------
# What a runner changed
# --------------------------------------------------------------------------

def result_tree(wt):
    """The runner's folder as it is right now, as a tree (committed or not, staged or not)."""
    return _tree(wt, seed_index=_index_path(wt))


def changes(base, wt, tree=None):
    """[{path, status ('A'|'M'|'D'), added, deleted}] — what the runner did to the snapshot."""
    tree = tree or result_tree(wt)
    if tree == _git(["rev-parse", base.commit + "^{tree}"], wt):
        return []
    status = {}
    out = _git(["diff", "--no-renames", "--name-status", "-z", base.commit, tree], wt)
    parts = out.split("\0")
    for i in range(0, len(parts) - 1, 2):
        status[parts[i + 1]] = parts[i][:1]
    rows = []
    out = _git(["diff", "--no-renames", "--numstat", "-z", base.commit, tree], wt)
    for rec in out.split("\0"):
        if not rec.strip():
            continue
        a, d, p = rec.split("\t", 2)
        rows.append({"path": p, "status": status.get(p, "M"), "added": int(a) if a.isdigit() else 0,
                     "deleted": int(d) if d.isdigit() else 0, "binary": not a.isdigit()})
    return rows


def diff(base, wt, path=None, tree=None, limit=400_000):
    """A unified diff of what the runner changed (one file, or everything)."""
    tree = tree or result_tree(wt)
    out = _git(["diff", "--no-renames", "--no-color", base.commit, tree] + (["--", path] if path else []), wt)
    return out if len(out) <= limit else out[:limit] + "\n… (diff truncated)\n"


def park(base, wt, dest, tree=None):
    """Write the runner's whole diff to `dest` (a .patch file) so a dropped runner can still be recovered with
    `git apply`. Returns False when there was nothing to park."""
    tree = tree or result_tree(wt)
    if tree == _git(["rev-parse", base.commit + "^{tree}"], wt):
        return False
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    _git(["diff", "--binary", "--no-renames", f"--output={dest}", base.commit, tree], wt)
    return True


def prune_trash(now=None):
    now = now or time.time()
    for f in FLEET_DIR.glob("*/trash/*.patch"):
        try:
            if now - f.stat().st_mtime > TRASH_DAYS * 86400:
                f.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------
# keep / undo
# --------------------------------------------------------------------------

def _hash_now(base, paths):
    """{path: blob id of the project's file as it is NOW} — None for a path that isn't a regular file there."""
    out = {p: None for p in paths}
    real = [p for p in paths if (base.root / p).is_file() and not (base.root / p).is_symlink()]
    if real:
        got = _git(["hash-object", "--stdin-paths"], base.root, git_dir=base.shadow,
                   work_tree=base.root if base.shadow else None, stdin_text="\n".join(real) + "\n").split("\n")
        out.update(dict(zip(real, got)))
    for p in paths:
        f = base.root / p
        if f.is_symlink():
            out[p] = _git(["hash-object", "--no-filters", "--stdin"], base.root, git_dir=base.shadow,
                          stdin_text=os.readlink(f))
    return out


def _raw(base, wt, tree):
    """[(path, status, old_id|None, new_id|None, old_mode, new_mode)] between the snapshot and the runner."""
    out = _git(["diff", "--raw", "--no-renames", "--abbrev=40", "-z", base.commit, tree], wt)
    parts, rows = out.split("\0"), []
    for i in range(0, len(parts) - 1, 2):
        meta, path = parts[i].lstrip(":").split(), parts[i + 1]
        zero = "0" * 40
        rows.append((path, meta[4][:1], None if meta[2] == zero else meta[2], None if meta[3] == zero else meta[3],
                     meta[0], meta[1]))
    return rows


def plan_keep(base, wt, tree=None):
    """Compare every file the runner changed with the project as it is NOW.
    Returns [{path, status, state}] where state is
      'take'  — yours is still what the runner started from: its version replaces yours
      'same'  — yours already equals the runner's
      'merge' — you changed it too: needs a line-by-line merge (text files that both sides modified)
      'chmod' — the runner only made it executable (or not); the content is left alone
      'clash' — you changed it too and it can't be merged (one side deleted or added it, or it's binary)"""
    tree = tree or result_tree(wt)
    rows = _raw(base, wt, tree)
    now = _hash_now(base, [r[0] for r in rows])
    plan = []
    for path, status, old, new, old_mode, new_mode in rows:
        cur = now[path]
        if old and old == new:                  # only the executable bit changed
            f = base.root / path
            same_bit = os.name == "nt" or (f.is_file() and os.access(f, os.X_OK) == (new_mode == "100755"))
            state = "clash" if cur is None else ("same" if same_bit else "chmod")
        elif cur == new and (new is not None or not (base.root / path).exists()):
            state = "same"
        elif cur == old:
            state = "take"
        elif old and new and cur and "120000" not in (old_mode, new_mode):
            state = "merge"
        else:
            state = "clash"
        plan.append({"path": path, "status": status, "state": state, "old": old, "new": new,
                     "mode_changed": old_mode != new_mode})
    return plan


def _merged(base, wt, row):
    """Line-merge the runner's change into the user's edited file. Returns bytes, or None on a conflict."""
    d = tempfile.mkdtemp(prefix="chode-merge-")
    try:
        ours, orig = os.path.join(d, "ours"), os.path.join(d, "base")
        shutil.copyfile(base.root / row["path"], ours)
        # the snapshot's version as it would be checked out here (same line endings as the files on disk)
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        p = subprocess.run(["git", "cat-file", "--filters", f"--path={row['path']}", row["old"]], cwd=str(wt),
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60, **kw)
        if p.returncode != 0:
            return None
        Path(orig).write_bytes(p.stdout)
        m = subprocess.run(["git", "merge-file", "-p", ours, orig, str(Path(wt) / row["path"])], cwd=str(wt),
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60, **kw)
        return m.stdout if m.returncode == 0 else None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def keep(base, wt, undo_dir, tree=None):
    """Bring the runner's work into the project. All or nothing: when a file can't be merged, nothing is written.
    Returns {"ok", "applied": [paths], "merged": [paths], "conflicts": [paths], "error"}."""
    wt = Path(wt)
    plan = plan_keep(base, wt, tree)
    conflicts = [r["path"] for r in plan if r["state"] == "clash"]
    merged = {}
    for r in plan:
        if r["state"] == "merge":
            data = _merged(base, wt, r)
            if data is None:
                conflicts.append(r["path"])
            else:
                merged[r["path"]] = data
    if conflicts:
        return {"ok": False, "applied": [], "merged": [], "conflicts": sorted(conflicts), "error": ""}
    todo = [r for r in plan if r["state"] in ("take", "merge", "chmod")]
    undo_dir = Path(undo_dir)
    if undo_dir.exists():
        shutil.rmtree(undo_dir, ignore_errors=True)
    undo_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for i, r in enumerate(todo):                 # 1. back up everything this will touch, before touching anything
        target = base.root / r["path"]
        entry = {"path": r["path"], "backup": None}
        if target.is_symlink() or target.is_file():
            entry["backup"] = f"{i:05d}"
            shutil.copy2(target, undo_dir / entry["backup"], follow_symlinks=False)
        manifest.append(entry)
    done = []
    try:                                         # 2. write
        for r, entry in zip(todo, manifest):
            target, src = base.root / r["path"], wt / r["path"]
            if r["state"] == "merge":
                target.write_bytes(merged[r["path"]])
                if r["mode_changed"]:
                    shutil.copymode(src, target)
            elif r["state"] == "chmod":
                shutil.copymode(src, target)
            elif r["new"] is None:
                if target.is_symlink() or target.exists():
                    target.unlink()
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.is_symlink() or (src.is_symlink() and target.exists()):
                    target.unlink()
                shutil.copy2(src, target, follow_symlinks=False)
            done.append(entry)
    except OSError as e:                         # a locked or read-only file: put back what was already written
        for entry in manifest[:len(done) + 1]:   # the ones written, plus the one that failed half-way
            _restore(base.root / entry["path"], undo_dir / entry["backup"] if entry["backup"] else None)
        shutil.rmtree(undo_dir, ignore_errors=True)
        return {"ok": False, "applied": [], "merged": [], "conflicts": [], "error": f"{e.filename or ''}: {e.strerror or e}"}
    after = _hash_now(base, [e["path"] for e in manifest])
    for entry in manifest:
        entry["wrote"] = after[entry["path"]]    # so undo can tell "still what keep wrote" from "edited since"
    (undo_dir / "manifest.json").write_text(json.dumps({"ts": time.time(), "files": manifest}), encoding="utf-8")
    return {"ok": True, "applied": [r["path"] for r in todo if r["state"] in ("take", "chmod")],
            "merged": sorted(merged), "conflicts": [], "error": ""}


def _restore(target, backup):
    try:
        if backup is None:
            if target.is_symlink() or target.exists():
                target.unlink()
        else:
            if target.is_symlink():
                target.unlink()
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup, target, follow_symlinks=False)
        return True
    except OSError:
        return False


def undo_keep(base, undo_dir):
    """Put back what `keep` replaced. A file edited since the keep is left alone and reported.
    Returns {"ok", "restored": [paths], "skipped": [paths]}."""
    undo_dir = Path(undo_dir)
    mf = undo_dir / "manifest.json"
    if not mf.exists():
        return {"ok": False, "restored": [], "skipped": []}
    files = json.loads(mf.read_text(encoding="utf-8"))["files"]
    now = _hash_now(base, [e["path"] for e in files])
    restored, skipped = [], []
    for e in files:
        if now[e["path"]] != e.get("wrote"):
            skipped.append(e["path"])
        elif _restore(base.root / e["path"], undo_dir / e["backup"] if e["backup"] else None):
            restored.append(e["path"])
        else:
            skipped.append(e["path"])
    if not skipped:
        shutil.rmtree(undo_dir, ignore_errors=True)
    return {"ok": True, "restored": restored, "skipped": skipped}


# --------------------------------------------------------------------------
# A runner: one CHODE process in one private copy. The run's folder is the whole protocol:
#   <run>/<n>/spec.json      what to do                     (written by whoever started it)
#   <run>/<n>/state.json     how it is going                (rewritten by the runner every couple of seconds)
#   <run>/<n>/events.jsonl   everything it says and does    (one JSON object per line, append-only)
#   <run>/<n>/answers/<id>   the human's reply to a permission request or a question
# Files, not sockets: a terminal board, the Deck and a second window can all watch and answer at once, and
# nothing is lost when the window that started a runner goes away.
# --------------------------------------------------------------------------

LIVE = ("starting", "working", "waiting")
STALE_AFTER = 20            # seconds without a heartbeat before a live runner counts as lost
WAIT_MAX = 24 * 3600        # how long a runner waits for the human before it takes "no" for an answer
RUNNER_NOTE = ("You are working in your own private copy of the project, so you can change files freely: nothing "
               "reaches the user's real files until they review your work and keep it. Do the whole task yourself, "
               "check it when you can, and finish with a short summary: what you changed, which files, and anything "
               "the user should look at. Don't commit, push or publish.")


def _write_json(path, obj):
    tmp = Path(f"{path}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:             # Windows: a reader has the file open for a moment
            time.sleep(0.05 * (attempt + 1))
    try:
        tmp.unlink()
    except OSError:
        pass


def _read_json(path, default=None):
    for _ in range(3):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default
        except (OSError, ValueError):
            time.sleep(0.03)
    return default


def _plain(s):
    from .ui import _strip_ansi
    return _strip_ansi(str(s)).strip()


def _event_ui_class():
    from .ui import TerminalUI

    class EventUI(TerminalUI):
        """The runner's "screen": every UI call becomes a line in events.jsonl; a permission request waits for a
        file in answers/. Same event names as the Deck, so the same page can draw both."""
        name = "fleet"
        interactive = True

        def __init__(self, rdir):
            super().__init__(quiet=True)
            self.rdir = Path(rdir)
            (self.rdir / "answers").mkdir(parents=True, exist_ok=True)
            self.out = open(self.rdir / "events.jsonl", "a", encoding="utf-8")
            self.lock = threading.RLock()
            self.state = _read_json(self.rdir / "state.json", {}) or {}
            self.client = None
            self._text, self._pending, self._flushed = [], [], 0.0
            self._beat = None

        # -- plumbing --
        def emit(self, kind, **data):
            with self.lock:
                try:
                    self.out.write(json.dumps({"kind": kind, "ts": round(time.time(), 2), **data}, ensure_ascii=False) + "\n")
                    self.out.flush()
                except (OSError, ValueError):
                    pass

        def set(self, **kw):
            with self.lock:
                self.state.update(kw)
                self.state["heartbeat"] = time.time()
                c = self.client
                if c is not None:
                    self.state.update(tokens_in=c.total_in, tokens_out=c.total_out, cost=round(c.total_cost, 4),
                                      provider=c.provider, model=c.model, plan=c.api_style == "plan")
                try:
                    _write_json(self.rdir / "state.json", self.state)
                except OSError:
                    pass

        def start_heartbeat(self):
            def beat():
                while self._beat is not None:
                    time.sleep(2)
                    if self._beat is not None:
                        self.set()
            self._beat = threading.Thread(target=beat, daemon=True)
            self._beat.start()

        def close(self):
            self._beat = None
            with self.lock:
                try:
                    self.out.close()
                except OSError:
                    pass

        # -- UI protocol --
        def text_start(self, dimmed=False):
            self._text, self._pending = [], []
            self.emit("text_start")

        def text_delta(self, s):
            self._text.append(s)
            self._pending.append(s)
            if time.time() - self._flushed > 0.25:
                self.emit("text_delta", text="".join(self._pending))
                self._pending, self._flushed = [], time.time()

        def text_end(self):
            text = "".join(self._text)
            self.emit("text_end", text=text)
            self._text, self._pending = [], []
            if text.strip():
                self.set(last=text.strip().splitlines()[0][:140])

        def text_full(self, text, dimmed=False):
            self.emit("text_start")
            self.emit("text_end", text=text, dimmed=dimmed)
            if text.strip():
                self.set(last=text.strip().splitlines()[0][:140])

        def tool_start(self, name, preview):
            self.emit("tool_start", name=name, preview=_plain(preview))
            self.set(last=f"{name} {_plain(preview)}"[:140])

        def tool_result(self, name, result):
            self.emit("tool_result", name=name, result=result[:6000])

        def tool_denied(self, name):
            self.emit("tool_denied", name=name)

        def todos(self, todos):
            self.emit("todos", todos=todos)

        def notice(self, msg, level="dim"):
            text = _plain(msg)
            if text:
                self.emit("notice", text=text, level=level)

        def status(self, text):
            self.notice(text)

        def thinking(self, label):
            ui = self

            class _T:
                def __enter__(self_):
                    ui.set(last=ui.state.get("last") or "thinking")
                    return self_

                def stop(self_):
                    pass

                def __exit__(self_, *a):
                    return False
            return _T()

        def _wait(self, kind, payload, summary):
            rid = secrets.token_hex(6)
            self.emit(kind, id=rid, **payload)
            self.set(status="waiting", waiting={"id": rid, "kind": kind, "summary": " ".join(summary.split())[:200],
                                                "danger": bool(payload.get("danger"))})
            f, ans, deadline = self.rdir / "answers" / rid, None, time.time() + WAIT_MAX
            while time.time() < deadline:
                if f.exists():
                    try:
                        ans = f.read_text(encoding="utf-8")
                        break
                    except OSError:
                        pass
                time.sleep(0.2)
            self.emit("resolved", id=rid, answer=ans)
            self.set(status="working", waiting=None)
            return ans

        def ask_permission(self, req):
            payload = {"name": req["name"], "describe": _plain(req.get("describe", "")), "diff": req.get("plain_diff", ""),
                       "outside": req.get("outside"), "danger": req.get("danger"), "sensitive": req.get("sensitive"),
                       "can_prefix": req.get("can_prefix"), "prefix_word": req.get("prefix_word"),
                       "args": {k: (v if len(json.dumps(v)) < 4000 else "…") for k, v in req.get("args", {}).items()}}
            ans = self._wait("permission", payload, f"{req['name']} {payload['describe']}")
            if req.get("danger"):
                return "y" if ans == "yes" else "n"
            return ans if ans in ("y", "n", "a", "p") else "n"

        def ask_user(self, question, default=""):
            ans = self._wait("question", {"question": question}, question)
            return ans if ans is not None else default

    return EventUI


def _merge_cfg(cfg, over):
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v


def runner_main(run_dir, n):
    """Entry point of a runner process (`chode fleet-runner <run> <n>`). Returns its exit code."""
    rdir = Path(run_dir) / str(n)
    spec = _read_json(rdir / "spec.json")
    if not spec:
        print(f"no runner spec in {rdir}", file=sys.stderr)
        return 2
    ui = _event_ui_class()(rdir)
    ui.set(status="starting", pid=os.getpid(), started=time.time(), ended=None, error="", waiting=None)
    stopped = []

    def on_term(*_a):                       # `stop` asks nicely first: the agent loop unwinds like a Ctrl-C
        stopped.append(1)
        raise KeyboardInterrupt
    try:
        signal.signal(signal.SIGTERM, on_term)
    except (ValueError, OSError, AttributeError):
        pass
    repl = None
    try:
        os.chdir(spec["cwd"])
        from .config import load_config
        from .repl import Repl
        cfg = load_config()
        for k in ("provider", "model", "mode"):
            if spec.get(k) is not None:
                cfg[k] = spec[k]
        _merge_cfg(cfg, spec.get("overrides"))
        cfg["intro"] = False
        cfg.setdefault("order", {})["auto_backup_hours"] = 0             # a runner's copy is not something to back up
        cfg.setdefault("publish", {})["autocommit"] = False
        cfg.setdefault("_project_keys", []).extend(["provider", "model", "mode", "intro"])   # this run's, never saved
        if spec.get("setup") and not spec.get("cont"):
            from .tools import run_shell
            ui.emit("notice", text=f"setup: {spec['setup']}", level="dim")
            ui.set(last=f"setup: {spec['setup']}"[:140])
            r = run_shell(spec["setup"], timeout=1800)
            if r.returncode != 0:
                ui.emit("notice", text=f"setup exited with code {r.returncode}:\n{(r.stdout + r.stderr)[-1500:]}", level="warn")
        repl = Repl(cfg, None, ui=ui)
        repl.app.oneshot = True
        ui.client = repl.client
        ui.start_heartbeat()
        repl.boot(cont=bool(spec.get("cont")), quiet=True)
        ui.set(status="working")
        task = spec["task"]
        ui.emit("user", text=task)
        msg = task if task.startswith(("!", "#")) else (repl.preprocess_input(task) or task)
        if not spec.get("cont"):
            msg = RUNNER_NOTE + (("\n" + spec["hint"]) if spec.get("hint") else "") + "\n\nThe task:\n" + msg
        repl.run_turn(msg)
        final = next((m.get("content") or "" for m in reversed(repl.history) if m["role"] == "assistant" and (m.get("content") or "").strip()), "")
        if stopped:
            ui.set(status="stopped", ended=time.time(), final=final[:6000])
        elif repl.last_error is not None:
            err = repl.last_error
            ui.set(status="failed", ended=time.time(), error=f"[{getattr(err, 'kind', 'error')}] {' '.join(str(err).split())[:400]}", final=final[:6000])
        else:
            ui.set(status="done", ended=time.time(), final=final[:6000], last="done")
    except KeyboardInterrupt:
        ui.set(status="stopped", ended=time.time())
    except BaseException as e:              # never leave a runner looking alive after it died
        traceback.print_exc()
        ui.set(status="failed", ended=time.time(), error=f"{type(e).__name__}: {str(e)[:400]}")
    finally:
        try:
            if repl is not None:
                repl.store.save(repl.history, model=repl.client.model, provider=repl.client.provider)
                if repl.app.mcp:
                    repl.app.mcp.stop_all()
        except Exception:
            pass
        ui.emit("end", status=ui.state.get("status"))
        ui.close()
    return 0 if ui.state.get("status") == "done" else 1


def _child_env():
    env = dict(os.environ)
    here = str(Path(__file__).resolve().parent.parent)      # works from a checkout that was never pip-installed
    env["PYTHONPATH"] = here + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1", CHODE_NO_INTRO="1", CHODE_HOME=str(CONFIG_DIR),
               CHODE_FLEET_RUNNER="1", NO_COLOR="1")
    return env


_procs = {}                 # (run dir, n) -> Popen, so finished children are reaped while this process lives


def _spawn(rdir, n, cwd):
    kw = {"creationflags": 0x00000200} if os.name == "nt" else {"start_new_session": True}   # own group: our Ctrl-C isn't theirs
    with open(Path(rdir) / str(n) / "log.txt", "ab") as log:
        p = subprocess.Popen([sys.executable, "-m", "chode", "fleet-runner", str(rdir), str(n)], cwd=str(cwd),
                             stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=_child_env(), **kw)
    _procs[(str(rdir), int(n))] = p
    return p


def _alive(pid):
    if not pid:
        return False
    if os.name == "nt":
        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/NH"], capture_output=True, text=True,
                                 timeout=10, creationflags=0x08000000).stdout
            return str(int(pid)) in out
        except Exception:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError):
        return False


def _kill(pid, proc=None):
    """Stop a runner and everything it started. Asks first (the agent loop unwinds), then insists."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, timeout=30,
                       creationflags=0x08000000)
        return
    try:
        os.kill(int(pid), signal.SIGTERM)
    except OSError:
        return
    for _ in range(40):
        if (proc.poll() is not None) if proc is not None else not _alive(pid):
            return
        time.sleep(0.1)
    try:
        os.killpg(int(pid), signal.SIGKILL)
    except OSError:
        pass


# --------------------------------------------------------------------------
# A run: one snapshot, one or more runners
# --------------------------------------------------------------------------

def project_root(cwd=None):
    """The folder a run is filed under: the repo's top folder, or the plain folder itself."""
    cwd = Path(cwd or Path.cwd()).resolve()
    if have_git() and _git(["rev-parse", "--is-inside-work-tree"], cwd, check=False) == "true":
        root = Path(_git(["rev-parse", "--show-toplevel"], cwd)).resolve()
        if not (root == Path.home().resolve() and cwd != root):
            return root
    return cwd


def runs_home(cwd=None):
    return FLEET_DIR / project_key(project_root(cwd))


class Run:
    def __init__(self, path):
        self.dir = Path(path)
        self.meta = _read_json(self.dir / "run.json", {}) or {}
        self.id = self.meta.get("id", self.dir.name)
        self.base = Base.from_dict(self.meta["base"]) if self.meta.get("base") else None
        self._cache = {}                    # n -> (stamp, changes)

    # -- reading --
    def numbers(self):
        return sorted(int(d.name) for d in self.dir.iterdir() if d.name.isdigit() and (d / "spec.json").exists())

    def spec(self, n):
        return _read_json(self.dir / str(n) / "spec.json", {}) or {}

    def state(self, n):
        """The runner's state, with `status` corrected to 'lost' when a live runner stopped reporting."""
        st = dict(_read_json(self.dir / str(n) / "state.json", {}) or {})
        st.setdefault("status", "queued")
        if st["status"] in LIVE and time.time() - (st.get("heartbeat") or 0) > STALE_AFTER:
            p = _procs.get((str(self.dir), int(n)))
            if (p is None or p.poll() is not None) and not _alive(st.get("pid")):
                st["status"] = "lost"
        for p in list(_procs.values()):     # reap
            p.poll()
        return st

    def worktree(self, n):
        w = self.spec(n).get("worktree")
        return Path(w) if w and Path(w).is_dir() else None

    def changes(self, n, fresh=False):
        wt = self.worktree(n)
        if not wt:
            return self._cache.get(n, (None, []))[1]
        ev = self.dir / str(n) / "events.jsonl"
        stamp = (ev.stat().st_size if ev.exists() else 0, self.state(n).get("status"))
        hit = self._cache.get(n)
        if hit and hit[0] == stamp and not fresh:
            return hit[1]
        rows = changes(self.base, wt)           # a failure here must be seen: it is NOT "no changes"
        self._cache[n] = (stamp, rows)
        return rows

    def summary(self, n, with_changes=True):
        sp, st = self.spec(n), self.state(n)
        rows, unread = [], ""
        if with_changes:
            try:
                rows = self.changes(n)
            except FleetError as e:
                unread = str(e)
        end = st.get("ended") or (time.time() if st["status"] in LIVE else st.get("heartbeat") or time.time())
        return {"n": n, "run": self.id, "task": sp.get("task", ""), "hint": sp.get("hint", ""),
                "provider": st.get("provider") or sp.get("provider") or "", "model": st.get("model") or sp.get("model") or "",
                "mode": sp.get("mode", ""), "status": st["status"], "last": st.get("last", ""), "waiting": st.get("waiting"),
                "elapsed": max(0, int(end - st["started"])) if st.get("started") else 0,
                "tokens_in": st.get("tokens_in", 0), "tokens_out": st.get("tokens_out", 0), "cost": st.get("cost", 0),
                "plan": st.get("plan", False), "error": st.get("error", ""), "final": st.get("final", ""),
                "files": len(rows), "added": sum(r["added"] for r in rows), "deleted": sum(r["deleted"] for r in rows),
                "kept": self.meta.get("kept") == n, "gone": self.worktree(n) is None, "unread": unread}

    def summaries(self, with_changes=True):
        return [self.summary(n, with_changes) for n in self.numbers()]

    def active(self):
        return any(self.state(n)["status"] in LIVE for n in self.numbers())

    def events(self, n, offset=0):
        """(events, next offset): complete lines of the runner's event log from a byte offset."""
        f = self.dir / str(n) / "events.jsonl"
        try:
            with open(f, "rb") as fh:
                fh.seek(offset)
                data = fh.read()
        except OSError:
            return [], offset
        cut = data.rfind(b"\n") + 1
        out = []
        for line in data[:cut].splitlines():
            try:
                out.append(json.loads(line.decode("utf-8", "replace")))
            except ValueError:
                pass
        return out, offset + cut

    # -- acting --
    def start(self, n):
        sp = self.spec(n)
        if self.state(n)["status"] in LIVE:
            return False
        _write_json(self.dir / str(n) / "state.json", {**(_read_json(self.dir / str(n) / "state.json", {}) or {}),
                                                        "status": "starting", "heartbeat": time.time(), "ended": None,
                                                        "error": "", "waiting": None})
        _spawn(self.dir, n, sp["cwd"])
        return True

    def start_all(self):
        for n in self.numbers():
            if self.state(n)["status"] == "queued":
                self.start(n)

    def answer(self, n, rid, text):
        d = self.dir / str(n) / "answers"
        if not rid or not all(c in "0123456789abcdef" for c in rid) or not d.is_dir():
            return False
        tmp = d / f".{rid}.tmp"
        tmp.write_text(str(text), encoding="utf-8")
        os.replace(tmp, d / rid)
        return True

    def stop(self, n):
        st = self.state(n)
        if st["status"] not in LIVE:
            return False
        p = _procs.get((str(self.dir), int(n)))
        if st.get("pid") and (p is not None or time.time() - (st.get("heartbeat") or 0) < STALE_AFTER):
            _kill(st["pid"], p)             # a stale pid may belong to someone else by now: never signal it
        raw = _read_json(self.dir / str(n) / "state.json", {}) or {}
        if raw.get("status") in LIVE:
            raw.update(status="stopped", ended=time.time(), waiting=None)
            _write_json(self.dir / str(n) / "state.json", raw)
        return True

    def tell(self, n, text):
        """Send a runner back to work with a follow-up (it keeps its conversation and its files)."""
        if self.state(n)["status"] in LIVE:
            raise FleetError(f"runner {n} is still working — wait for it, or stop it first")
        if not self.worktree(n):
            raise FleetError(f"runner {n}'s copy of the project is gone (it was dropped)")
        sp = self.spec(n)
        sp.update(task=text, cont=True)
        _write_json(self.dir / str(n) / "spec.json", sp)
        return self.start(n)

    def diff(self, n, path=None):
        wt = self.worktree(n)
        if not wt:
            raise FleetError(f"runner {n}'s copy of the project is gone (it was dropped)")
        return diff(self.base, wt, path)

    def _undo_dir(self):
        return self.dir / "undo"

    def keep(self, n):
        if self.state(n)["status"] in LIVE:
            raise FleetError(f"runner {n} is still working — wait for it, or stop it first")
        wt = self.worktree(n)
        if not wt:
            raise FleetError(f"runner {n}'s copy of the project is gone (it was dropped)")
        if self.meta.get("kept") and (self._undo_dir() / "manifest.json").exists():
            raise FleetError(f"runner {self.meta['kept']} was already kept from this run — undo that first if you want this one instead")
        r = keep(self.base, wt, self._undo_dir())
        if r["ok"]:
            self.meta["kept"] = n
            _write_json(self.dir / "run.json", self.meta)
        return r

    def undo(self):
        r = undo_keep(self.base, self._undo_dir())
        if r["ok"] and not r["skipped"]:
            self.meta["kept"] = None
            _write_json(self.dir / "run.json", self.meta)
        return r

    def drop(self, n):
        """Discard a runner: its diff is parked in the trash, then its copy goes away."""
        self.stop(n)
        wt = self.worktree(n)
        sp = self.spec(n)
        parked = None
        if wt:
            dest = self.dir.parent / "trash" / f"{self.id}-{n}.patch"
            try:
                parked = str(dest) if park(self.base, wt, dest) else None
            except FleetError as e:             # its changes could not be saved, so its copy stays where it is
                raise FleetError(f"runner {n} was NOT dropped: its changes could not be parked ({e}). "
                                 f"Its copy is untouched: {wt}")
            remove_copy(self.base, wt, sp.get("ref", ""))
        self._cache.pop(n, None)
        return parked

    def drop_all(self):
        """Drop every runner that can be dropped safely. Returns the parked patch paths (None = had no changes);
        a runner whose changes can't be parked keeps its copy and is reported in `self.undropped`."""
        out, self.undropped = [], []
        for n in self.numbers():
            if self.worktree(n):
                try:
                    out.append(self.drop(n))
                except FleetError as e:
                    self.undropped.append((n, str(e)))
        return out


def new_run(entries, kind="race", cwd=None, label="", setup="", copy=COPY_IGNORED):
    """Snapshot the folder and prepare one runner per entry ({task, provider, model, mode, hint, overrides}).
    Nothing is started yet: call run.start_all()."""
    if os.environ.get("CHODE_FLEET_RUNNER"):
        raise FleetError("a runner can't start runners of its own")
    if not entries:
        raise FleetError("nothing to run")
    base = snapshot(cwd)
    prune_trash()
    home = FLEET_DIR / project_key(base.root)
    rid = time.strftime("%m%d-%H%M%S")
    while (home / rid).exists():
        rid += "x"
    rdir = home / rid
    rdir.mkdir(parents=True)
    made = []
    try:
        for i, e in enumerate(entries, 1):
            wt, ref = WT_DIR / f"{project_key(base.root)[:6]}-{rid}-{i}", f"{rid}-{i}"
            start = add_copy(base, wt, ref, copy=copy)
            made.append((wt, ref))
            d = rdir / str(i)
            d.mkdir()
            _write_json(d / "spec.json", {"n": i, "task": e["task"], "hint": e.get("hint", ""), "provider": e.get("provider"),
                                          "model": e.get("model"), "mode": e.get("mode"), "overrides": e.get("overrides") or {},
                                          "ref": ref, "worktree": str(wt), "cwd": str(start), "setup": setup, "cont": False})
            _write_json(d / "state.json", {"status": "queued"})
    except BaseException:
        for wt, ref in made:
            remove_copy(base, wt, ref)
        shutil.rmtree(rdir, ignore_errors=True)
        raise
    _write_json(rdir / "run.json", {"id": rid, "kind": kind, "task": label or entries[0]["task"], "created": time.time(),
                                    "base": base.to_dict(), "kept": None})
    return Run(rdir)


def list_runs(cwd=None, home=None):
    """This project's runs, newest first. (`home` skips working out where the project's runs live.)"""
    home = home or runs_home(cwd)
    if not home.is_dir():
        return []
    out = [Run(d) for d in home.iterdir() if d.is_dir() and (d / "run.json").exists()]
    return sorted((r for r in out if r.base), key=lambda r: r.meta.get("created", 0), reverse=True)


def find_run(cwd=None, rid=None):
    runs = list_runs(cwd)
    if rid:
        return next((r for r in runs if r.id == rid), None)
    return runs[0] if runs else None
