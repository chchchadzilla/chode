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
import errno
import filecmp
import json
import os
import re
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

from .paths import CONFIG_DIR
from .session import project_key

FLEET_DIR = CONFIG_DIR / "fleet"
WT_DIR = CONFIG_DIR / "wt"                      # runners' copies; short on purpose: Windows paths have a length limit
TRASH_DAYS = 14

# CHODE's own scratch files: never part of a snapshot, a diff or a keep
NOISE = (".chode/index.json", ".chode/index.vec")
# Kept out of a plain folder's shadow repository (a git repo uses its own .gitignore): only what nobody writes by
# hand — package and cache folders — and secrets. `build/`, `dist/` and `vendor/` are deliberately NOT here: in a
# folder with no .gitignore nobody has said they are throwaway, and a runner that can't see them can't work in them.
SHADOW_SKIP = (".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache",
               ".tox", ".cache", ".next", ".nuxt", ".svelte-kit", ".turbo", ".parcel-cache", ".gradle", ".dart_tool",
               ".terraform", ".idea")
# What tools leave behind by merely running. Never part of a snapshot or of a runner's changes UNLESS the project
# tracks it or its own .gitignore says otherwise — so a project with no .gitignore doesn't get its node_modules
# copied for every runner, and a runner that ran Python doesn't "change" __pycache__.
JUNK = sorted(d + "/" for d in SHADOW_SKIP if d != ".git") + ["*.pyc", "*.pyo", ".DS_Store", "Thumbs.db"]
SHADOW_EXCLUDES = JUNK + [".env", ".env.*"]
# ignored files a runner still needs to do its job: copied into each copy, never into a snapshot
COPY_IGNORED = (".env", ".env.local", ".chode")
PLAIN_MAX_FILES, PLAIN_MAX_MB = 20000, 500
PARK_MAX_MB = 200           # the most ignored-file weight `drop` will copy into the trash for one runner

NO_GIT = ("this needs git, and git isn't installed (or isn't on PATH).\n"
          "  Windows: winget install --id Git.Git   ·   macOS: xcode-select --install   ·   Linux: sudo apt install git\n"
          "  then open a NEW terminal")


class FleetError(RuntimeError):
    """Something the user can act on; the message is written for them."""


def have_git():
    return bool(shutil.which("git"))


_own_ignore = ["", 0.0]


def _user_ignore_rules():
    """The user's own global git ignore file, as text (asked for at most once a minute)."""
    if time.time() - _own_ignore[1] < 60:
        return _own_ignore[0]
    own = ""
    try:
        cfg = subprocess.run(["git", "config", "--get", "core.excludesFile"], capture_output=True, text=True, timeout=20,
                             stdin=subprocess.DEVNULL, **({"creationflags": 0x08000000} if os.name == "nt" else {})).stdout.strip()
        src = Path(cfg).expanduser() if cfg else Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "git" / "ignore"
        if src.is_file():
            own = src.read_text(encoding="utf-8", errors="replace").rstrip("\n") + "\n"
    except Exception:
        pass
    _own_ignore[:] = [own, time.time()]
    return own


_JUNK_NAMES = frozenset(d for d in SHADOW_SKIP if d != ".git")


def _excludes(folder, tracked=()):
    """Write a git "global ignore" file into `folder`: the user's own global rules, then JUNK, then one re-include
    for every TRACKED folder that merely has a junk-looking name (a package called `venv`, a vendored
    node_modules): new files in those are real work. Being the lowest-ranked ignore rules, the project's
    .gitignore still wins, and a tracked file is never hidden by them."""
    keep = set()
    for path in tracked:
        parts = path.split("/")
        for i, part in enumerate(parts[:-1]):
            if part in _JUNK_NAMES:
                keep.add("/".join(parts[:i + 1]))
    lines = [_user_ignore_rules().rstrip("\n")] + JUNK
    lines += ["!/" + re.sub(r"([\\*?\[\]#! ])", r"\\\1", d) + "/" for d in sorted(keep, key=lambda d: (d.count("/"), d))]
    f = Path(folder) / "chode-ignore"
    _write_lf(f, "\n".join(x for x in lines if x) + "\n")
    return f.as_posix()


def _write_lf(path, text):
    """Write a file git will read, byte for byte. Opened as text, a file on Windows gets "\\r\\n" for every "\\n",
    and git takes the "\\r" as part of the line: a path in `alternates` then names a folder that does not exist
    ("object directory C:/.../.git/objects? does not exist"), which stopped every race on Windows."""
    Path(path).write_bytes(text.encode("utf-8"))


def _text(raw):
    """A program's output as text, line endings folded to "\\n" (what reading it in text mode did)."""
    return (raw or b"").decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def _git(args, cwd, git_dir=None, work_tree=None, env=None, check=True, timeout=120, stdin_text=None, safe=False,
         excludes=None):
    """Run git; return stdout without the trailing newline. Raises FleetError (with git's own words) when it fails.
    `safe` is for anything that reads a runner's copy: no file-watcher program, no hooks. `excludes`: an ignore
    file to use as git's global one (see _excludes)."""
    cmd = ["git"]
    if git_dir:
        cmd += ["--git-dir", str(git_dir)]
    if work_tree:
        cmd += ["--work-tree", str(work_tree)]
    cmd += ["-c", "core.quotepath=off", "-c", "advice.addEmbeddedRepo=false"]
    if safe:
        cmd += ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull]
    if excludes:
        cmd += ["-c", "core.excludesFile=" + str(excludes)]
    cmd += [str(a) for a in args]
    e = dict(os.environ)
    e.update(env or {})
    e["GIT_TERMINAL_PROMPT"] = "0"
    e.pop("GIT_DIR", None)
    e.pop("GIT_WORK_TREE", None)
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000        # CREATE_NO_WINDOW: no console flash when the Deck runs this
    try:
        # What git is told goes in as the bytes it was given: in text mode Windows turns each "\\n" into "\\r\\n".
        told = stdin_text.encode("utf-8") if stdin_text is not None else None
        p = subprocess.run(cmd, cwd=str(cwd), env=e, capture_output=True, timeout=timeout, input=told,
                           stdin=None if told is not None else subprocess.DEVNULL, **kw)
    except FileNotFoundError:
        raise FleetError(NO_GIT)
    except subprocess.TimeoutExpired:
        raise FleetError(f"git {args[0]} took longer than {timeout}s in {cwd}")
    out = _text(p.stdout)
    if check and p.returncode != 0:
        raise FleetError(f"git {args[0]} failed: {(_text(p.stderr) or out).strip()[:400]}")
    return out.rstrip("\n") if p.returncode == 0 else ""


class Base:
    """What runners start from: a commit holding the folder as it was, and where that folder is."""

    def __init__(self, root, prefix, commit, shadow=None):
        self.root = Path(root)                  # top of the snapshot: the repo's top folder, or the plain folder
        self.prefix = prefix                    # where the user was standing inside it ("" or "sub/dir")
        self.commit = commit
        self.shadow = Path(shadow) if shadow else None     # the shadow git dir of a plain folder
        self.left_out = []                      # brand-new git repositories inside it that no snapshot can hold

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


_UNBORN = re.compile(r"error: '(.+?)/?' does not have a commit checked out")


def _tree(cwd, git_dir=None, work_tree=None, seed_index=None, safe=False, left_out=None):
    """The tree of everything in the folder right now (tracked + untracked − ignored), built in a throwaway
    index so the real one is never touched. A folder that is a brand-new git repository of its own (no commit
    yet) can't be recorded by git at all: it is left out, and named in `left_out`."""
    d = tempfile.mkdtemp(prefix="chode-idx-")
    idx = os.path.join(d, "index")
    try:
        if seed_index and os.path.isfile(seed_index):
            # Start from the real index so a big repo isn't re-hashed every time. copy2, not copyfile: git decides
            # whether a file "edited in the same second the index was written" needs a content check by comparing
            # against the index file's own timestamp, and a fresh timestamp would make it skip that check.
            shutil.copy2(seed_index, idx)
        env = {"GIT_INDEX_FILE": idx}
        tracked = _git(["ls-files", "-z"], cwd, git_dir=git_dir, work_tree=work_tree, env=env, safe=safe, timeout=300)
        ignore = _excludes(d, tracked.split("\0"))
        skip = []
        while True:
            try:
                _git(["add", "-A", "--", "."] + [f":(exclude,top){d}" for d in skip], cwd, git_dir=git_dir,
                     work_tree=work_tree, env=env, timeout=900, safe=safe, excludes=ignore)
                break
            except FleetError as e:
                m = _UNBORN.search(str(e))
                if not m or m.group(1) in skip or len(skip) > 50:
                    raise
                skip.append(m.group(1))
        if left_out is not None:
            left_out.extend(skip)
        # CHODE's own scratch files leave the index again. (Not an exclude pathspec on `add`: git refuses one that
        # points into a folder the project's .gitignore ignores, and `.chode/` usually is ignored.)
        _git(["rm", "-r", "-q", "--cached", "--ignore-unmatch", "--"] + list(NOISE), cwd, git_dir=git_dir,
             work_tree=work_tree, env=env, safe=safe)
        return _git(["write-tree"], cwd, git_dir=git_dir, work_tree=work_tree, env=env, safe=safe)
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
    skip = set(SHADOW_SKIP)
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
        left = []
        tree = _tree(root, seed_index=_index_path(root), left_out=left)
        if head and _git(["rev-parse", "HEAD^{tree}"], root) == tree:
            base = Base(root, prefix, head)     # nothing uncommitted: runners start from HEAD itself
        else:
            base = Base(root, prefix, _git(["commit-tree", tree] + (["-p", head] if head else []) +
                                           ["-m", "chode: snapshot of the working folder"], root, env=_ident_env(root)))
        base.left_out = left
        return base
    _plain_guard(root)
    shadow = FLEET_DIR / project_key(root) / "shadow.git"
    if not (shadow / "HEAD").exists():
        shadow.parent.mkdir(parents=True, exist_ok=True)
        _git(["init", "-q", "--bare", "--template=", str(shadow)], root)
    (shadow / "info").mkdir(exist_ok=True)          # every time, so a newer CHODE's list reaches an older shadow
    _write_lf(shadow / "info" / "exclude", "\n".join(SHADOW_EXCLUDES) + "\n")
    left = []
    tree = _tree(root, git_dir=shadow, work_tree=root, left_out=left)
    last = _git(["rev-parse", "-q", "--verify", "refs/chode/last^{commit}"], root, git_dir=shadow, check=False)
    if last and _git(["rev-parse", "refs/chode/last^{tree}"], root, git_dir=shadow) == tree:
        base = Base(root, "", last, shadow)
    else:
        commit = _git(["commit-tree", tree] + (["-p", last] if last else []) + ["-m", "chode: snapshot of the folder"],
                      root, git_dir=shadow, env=_ident_env(root, shadow))
        _git(["update-ref", "refs/chode/last", commit], root, git_dir=shadow)
        base = Base(root, "", commit, shadow)
    base.left_out = left
    return base


# --------------------------------------------------------------------------
# A runner's copy: its own repository, not a git worktree
#
# Worktrees share one repository: one stash, one set of branches, one config. An agent that runs `git stash pop`
# or `git branch -D` in a worktree reaches into everybody else's work. So each runner gets a private repository
# that only *reads* the project's history (git "alternates"): its stash, branches, index and config are its own,
# it has no remote to push to, and everything it writes stays in its own folder. Removing it is deleting a folder.
# --------------------------------------------------------------------------

# Only settings about CONTENT and identity come along. The ones that describe the disk (core.ignorecase,
# core.filemode, core.symlinks, core.precomposeunicode) are worked out by `git init` for the copy's own disk: a
# repository copied over from a Mac says ignorecase=true on a disk that tells README.md and Readme.md apart.
_INHERIT = ("core.autocrlf", "core.eol", "core.safecrlf", "core.longpaths", "user.name", "user.email")


def _ours(path):
    """Only ever delete folders CHODE made, under ~/.chode/wt."""
    p, top = Path(path).resolve(), WT_DIR.resolve()
    if top not in p.parents:
        raise FleetError(f"refusing to remove {p}: it is not one of CHODE's copies")
    return p


def _source_path(base, what):
    p = base.git(["rev-parse", "--git-path", what])
    return Path(p) if os.path.isabs(p) else (base.root / p)


def _insp(wt):
    """Where CHODE keeps ITS OWN git bookkeeping for a runner's copy: beside the copy, never inside it."""
    wt = Path(wt)
    return wt.with_name(wt.name + ".git")


def _inspector(base, wt, seed=None):
    """A runner can write anything into its copy — its own `.git` included: a setting that runs a program, a hook,
    a different HEAD, or no `.git` at all. So nothing here ever asks the copy's `.git` a question. The copy's FILES
    are read through a git dir of CHODE's own that the runner was never given, with file watchers and hooks off."""
    insp = _insp(wt)
    if not (insp / "HEAD").exists():
        _git(["init", "-q", "--bare", "--template=", str(insp)], Path(wt).parent)
        info = insp / "objects" / "info"
        info.mkdir(parents=True, exist_ok=True)
        _write_lf(info / "alternates", _source_path(base, "objects").resolve().as_posix() + "\n")
        for key in _INHERIT:                    # the settings that decide how files look on disk
            val = base.git(["config", "--get", key], check=False)
            if val:
                _git(["config", key, val], Path(wt).parent, git_dir=insp)
        src_exclude = _source_path(base, "info/exclude")
        if src_exclude.is_file():               # local ignore rules (and a plain folder's built-in ones)
            (insp / "info").mkdir(exist_ok=True)
            shutil.copyfile(src_exclude, insp / "info" / "exclude")
        if seed and os.path.isfile(seed):       # the freshly checked-out index: unchanged files are never re-read
            shutil.copy2(seed, insp / "index")
    return insp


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
        _write_lf(info / "alternates", _source_path(base, "objects").resolve().as_posix() + "\n")
        for key in _INHERIT:                    # the settings that decide how files look on disk, and who you are
            val = base.git(["config", "--get", key], check=False)
            if val:
                _git(["config", key, val], path)
        _git(["config", "core.fsmonitor", "false"], path)                # no watcher process holding the folder open
        src_exclude = _source_path(base, "info/exclude")
        if src_exclude.is_file():               # local ignore rules (and a plain folder's built-in ones)
            (path / ".git" / "info").mkdir(exist_ok=True)
            shutil.copyfile(src_exclude, path / ".git" / "info" / "exclude")
        try:
            _git(["checkout", "-q", "-B", "chode-runner", base.commit], path, timeout=900)
        except FleetError:                      # Git LFS can't fetch without a remote: check out the pointer files
            _git(["checkout", "-q", "-f", "-B", "chode-runner", base.commit], path, timeout=900,
                 env={"GIT_LFS_SKIP_SMUDGE": "1"})
        _inspector(base, path, seed=path / ".git" / "index")
    except BaseException:
        _rmtree(path)
        _rmtree(_insp(path))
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
    _rmtree(_insp(path))
    if name:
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

def _cgit(base, wt, args, **kw):
    """git over a runner's copy, through CHODE's own git dir (see _inspector)."""
    return _git(args, wt, git_dir=_inspector(base, wt), work_tree=wt, safe=True, **kw)


_DIFF = ["diff", "--no-renames", "--no-ext-diff", "--no-textconv"]


def result_tree(base, wt, left_out=None):
    """The runner's folder as it is right now, as a tree — whatever the runner did to its own `.git`. Folders
    git cannot record at all (a repository the runner started with `git init` and never committed to) are named
    in `left_out`."""
    insp = _inspector(base, wt)
    return _tree(wt, git_dir=insp, work_tree=wt, seed_index=insp / "index", safe=True, left_out=left_out)


def _base_tree(base, wt):
    return _cgit(base, wt, ["rev-parse", base.commit + "^{tree}"])


def changes(base, wt, tree=None):
    """[{path, status ('A'|'M'|'D'), added, deleted}] — what the runner did to the snapshot."""
    tree = tree or result_tree(base, wt)
    if tree == _base_tree(base, wt):
        return []
    status = {}
    out = _cgit(base, wt, _DIFF + ["--name-status", "-z", base.commit, tree])
    parts = out.split("\0")
    for i in range(0, len(parts) - 1, 2):
        status[parts[i + 1]] = parts[i][:1]
    rows = []
    out = _cgit(base, wt, _DIFF + ["--numstat", "-z", base.commit, tree])
    for rec in out.split("\0"):
        if not rec.strip():
            continue
        a, d, p = rec.split("\t", 2)
        rows.append({"path": p, "status": status.get(p, "M"), "added": int(a) if a.isdigit() else 0,
                     "deleted": int(d) if d.isdigit() else 0, "binary": not a.isdigit()})
    return rows


def diff(base, wt, path=None, tree=None, limit=400_000):
    """A unified diff of what the runner changed (one file, or everything)."""
    tree = tree or result_tree(base, wt)
    out = _cgit(base, wt, _DIFF + ["--no-color", base.commit, tree] + (["--", path] if path else []))
    return out if len(out) <= limit else out[:limit] + "\n… (diff truncated)\n"


def park(base, wt, dest, tree=None):
    """Write the runner's whole diff to `dest` (a .patch file) so a dropped runner can still be recovered with
    `git apply`. Returns False when there was nothing to park."""
    tree = tree or result_tree(base, wt)
    if tree == _base_tree(base, wt):
        return False
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    _cgit(base, wt, _DIFF + ["--binary", f"--output={dest}", base.commit, tree])
    return True


def nested_repos(base):
    """Folders inside the snapshot that are git repositories of their own. A runner gets each one as an EMPTY folder
    (their contents belong to another repository), so the user is told before anything runs."""
    out = base.git(["ls-tree", "-r", "-z", base.commit], check=False, timeout=300)
    return [rec.split("\t", 1)[1] for rec in out.split("\0") if rec.startswith("160000 ") and "\t" in rec]


_SCRATCH = (".coverage", ".DS_Store", "Thumbs.db", ".eslintcache", "npm-debug.log", "yarn-error.log")
_SCRATCH_ENDS = (".pyc", ".pyo", ".tmp", ".swp", ".tsbuildinfo")
_BYPRODUCT_DIRS = frozenset(SHADOW_SKIP)       # package and cache folders: what a tool makes, never anybody's work


def _scratch(leaf):
    return leaf in _SCRATCH or leaf.endswith(_SCRATCH_ENDS)


def _same_as_project(base, wt, rel):
    """Is this file in the runner's copy exactly the project's file of the same name? (Files copied in at the
    start keep their size and time, so most are answered without reading them.)"""
    mine, theirs = base.root / rel, Path(wt) / rel
    try:
        if mine.is_symlink() or theirs.is_symlink():
            return mine.is_symlink() and theirs.is_symlink() and os.readlink(mine) == os.readlink(theirs)
        return mine.is_file() and filecmp.cmp(mine, theirs, shallow=True)
    except OSError:
        return False


def unseen(base, wt, tree=None, nested=(), left_out=()):
    """What a runner left in its copy that a diff cannot show. Every list is complete: nothing is cut off.
      files — every ignored file (by .gitignore, or by the built-in list in a plain folder) that is new or
              differs from the project's, wherever it is: an edited `.env`, a report written into an ignored
              `data/` or `output/` folder, a new command file under `.chode/`
      dirs  — by-products, named only: package and cache folders (node_modules/, __pycache__/, .venv/ …) and
              tools' scratch files (.coverage, *.pyc)
      repos — folders that are git repositories of their own and hold something: one the runner made (git init
              or git clone inside its copy, committed to or not), or one of the project's that it was given
              empty and then wrote into
    A runner with `files` or `repos` did something, even when its diff is empty; `drop` parks all of them."""
    wt = Path(wt)
    tmp = tempfile.mkdtemp(prefix="chode-ign-")
    try:
        ignore = _excludes(tmp, _cgit(base, wt, ["ls-files", "-z"], timeout=300).split("\0"))
        out = _cgit(base, wt, ["ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"], timeout=300,
                    excludes=ignore)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    files, dirs, repos = [], [], []
    for rel in out.split("\0"):
        name = rel.rstrip("/")
        if not name or name in NOISE or name.split("/")[0] == ".git":
            continue
        leaf = name.rsplit("/", 1)[-1]
        if not rel.endswith("/"):
            if _scratch(leaf):
                dirs.append(rel)
            elif not _same_as_project(base, wt, rel):
                files.append(rel)
            continue
        if leaf in _BYPRODUCT_DIRS and not (leaf in ("venv", ".venv") and not (wt / name / "pyvenv.cfg").exists()):
            dirs.append(rel)                    # (a folder merely CALLED venv, with no environment in it, is looked into)
            continue
        for dirpath, dirnames, filenames in os.walk(wt / name):      # an ignored folder is looked INTO: file by file
            links = [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]
            dirnames[:] = [d for d in dirnames if d not in _BYPRODUCT_DIRS and d not in links]
            for fn in filenames + links:
                inner = os.path.relpath(os.path.join(dirpath, fn), wt).replace(os.sep, "/")
                if inner not in NOISE and not _scratch(fn) and not _same_as_project(base, wt, inner):
                    files.append(inner)
    for path, _status, _old, _new, _om, new_mode in _raw(base, wt, tree or result_tree(base, wt)):
        if new_mode == "160000":
            repos.append(path + "/")
    for path in list(nested) + list(left_out):
        try:
            if path + "/" not in repos and any((wt / path).iterdir()):
                repos.append(path + "/")
        except OSError:
            pass
    return {"files": sorted(set(files)), "dirs": sorted(set(dirs)), "repos": sorted(set(repos))}


def park_unseen(base, wt, dest, found, force=False):
    """Copy EVERY ignored file and own-repository folder a runner made into `dest` before its copy goes away.
    Returns the folder, or None when there was nothing. Raises when it is too much to copy (unless `force`)."""
    wt, dest = Path(wt), Path(dest)
    items = [f for f in found["files"]] + [r.rstrip("/") for r in found["repos"]]
    if not items:
        return None
    total = sum(folder_size(wt / i) if (wt / i).is_dir() and not (wt / i).is_symlink()
                else (os.lstat(wt / i).st_size if os.path.lexists(wt / i) else 0) for i in items)
    if total > PARK_MAX_MB * 1e6:
        if force:
            found["unparked"] = f"{len(items)} ignored files, {total / 1e6:.0f} MB"      # said, not silently skipped
            return None
        raise FleetError(f"it also holds {total / 1e6:.0f} MB in {len(items)} files that a diff can't carry "
                         f"({', '.join(items[:5])}{' …' if len(items) > 5 else ''}), more than the {PARK_MAX_MB} MB the "
                         "trash takes. Copy what you want out of it, then drop it with --yes")
    for i in items:
        src, dst = wt / i, dest / i
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            if src.is_dir() and not src.is_symlink():
                shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
            elif os.path.lexists(src):
                shutil.copy2(src, dst, follow_symlinks=False)
        except OSError as e:
            if not force:
                raise FleetError(f"{i} could not be copied to the trash ({e.strerror or e})")
    return str(dest)


def prune_trash(now=None):
    now = now or time.time()
    for f in list(FLEET_DIR.glob("*/trash/*.patch")) + list(FLEET_DIR.glob("*/trash/*.files")):
        try:
            if now - f.stat().st_mtime > TRASH_DAYS * 86400:
                _rmtree(f) if f.is_dir() else f.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------
# keep / undo
# --------------------------------------------------------------------------

def _kind(p):
    """What is at this path right now: 'file', 'link', 'dir', 'none' — or 'other' (a socket, a device)."""
    try:
        mode = os.lstat(p).st_mode
    except OSError:
        return "none"
    return "link" if stat.S_ISLNK(mode) else "file" if stat.S_ISREG(mode) else "dir" if stat.S_ISDIR(mode) else "other"


def _cquote(p):
    """A path as `git hash-object --stdin-paths` must be given it: a line that starts with a double quote is read
    as a quoted name, and a name can hold a line break, so those go in quoted form."""
    if p[:1] != '"' and "\n" not in p and "\r" not in p:
        return p
    return '"' + p.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r") + '"'


def _now(base, paths):
    """{path: (kind, id, raw)} for the project's files as they are NOW; both ids are None for anything that is not
    a file or a symlink. `id` is what git would store for the file under the project's line-ending settings and
    `raw` is the id of its bytes exactly as they are. A file IS a stored one when either matches (`_is`): where
    core.autocrlf is on (Git for Windows sets it), git still leaves a file alone that was stored with "\r\n", so
    going by `id` alone would say you had changed every such file."""
    paths = list(dict.fromkeys(paths))
    out = {p: (_kind(base.root / p), None, None) for p in paths}
    real = [p for p in paths if out[p][0] == "file"]
    if real:
        asked = "".join(_cquote(p) + "\n" for p in real)
        both = []
        for how in ([], ["--no-filters"]):
            got = _git(["hash-object"] + how + ["--stdin-paths"], base.root, git_dir=base.shadow,
                       work_tree=base.root if base.shadow else None, stdin_text=asked, timeout=900).split("\n")
            if len(got) != len(real) or not all(got):
                raise FleetError("git could not read every file it was asked about, so nothing was changed "
                                 f"({len(real)} asked, {len([g for g in got if g])} answered)")
            both.append(got)
        for p, g, r in zip(real, *both):
            out[p] = ("file", g, r)
    for p in paths:
        if out[p][0] == "link":
            g = _git(["hash-object", "--no-filters", "--stdin"], base.root, git_dir=base.shadow,
                     stdin_text=os.readlink(base.root / p))
            out[p] = ("link", g, g)
    return out


def _is(entry, kind, blob):
    """Is this entry of `_now` a `kind` whose content is the stored `blob`? (None: nothing with content.)"""
    return entry[0] == kind and blob in entry[1:]


def _hash_now(base, paths):
    """{path: blob id of the project's file as it is NOW} — None for a path that isn't a file or symlink there."""
    return {p: v[1] for p, v in _now(base, paths).items()}


def _raw(base, wt, tree):
    """[(path, status, old_id|None, new_id|None, old_mode, new_mode)] between the snapshot and the runner."""
    out = _cgit(base, wt, _DIFF + ["--raw", "--no-abbrev", "-z", base.commit, tree])
    parts, rows = out.split("\0"), []
    for i in range(0, len(parts) - 1, 2):
        meta, path = parts[i].lstrip(":").split(), parts[i + 1]
        rows.append((path, meta[4][:1], None if not meta[2].strip("0") else meta[2], None if not meta[3].strip("0") else meta[3],
                     meta[0], meta[1]))
    return rows


def _parents(path):
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def plan_keep(base, wt, tree=None):
    """Compare every file the runner changed with the project as it is NOW.
    Returns [{path, status, state}] where state is
      'take'  — yours is still what the runner started from: its version replaces yours
      'same'  — yours already equals the runner's
      'merge' — you changed it too: needs a line-by-line merge (text files that both sides modified)
      'chmod' — the runner only made it executable (or not); the content is left alone
      'skip'  — a git repository of its own: never moved by a keep (see `unseen`)
      'clash' — it can't be done without losing something of yours: you changed or deleted the file too and it
                can't be merged, or a file would have to become a folder (or the reverse) where you still have
                files the runner never saw, or the way there now leads through a symlink"""
    tree = tree or result_tree(base, wt)
    rows = _raw(base, wt, tree)
    now = _now(base, [r[0] for r in rows])
    plan = []
    for path, status, old, new, old_mode, new_mode in rows:
        kind = now[path][0]

        def is_(blob, mode, entry=now[path]):   # is the project's file exactly this entry of a tree?
            if blob is None:
                return entry[0] == "none"
            return _is(entry, "link" if mode == "120000" else "file", blob)

        over_dir = False
        if "\ufffd" in path:
            state = "clash"                     # a name that is not valid UTF-8: it can't be found again on disk
        elif "160000" in (old_mode, new_mode):
            state = "skip"
        elif old and old == new and {old_mode, new_mode} <= {"100644", "100755"}:   # only the executable bit changed
            f = base.root / path
            same_bit = os.name == "nt" or (kind == "file" and os.access(f, os.X_OK) == (new_mode == "100755"))
            state = "clash" if kind != "file" else ("same" if same_bit else "chmod")
        elif is_(new, new_mode):
            state = "same"
        elif new is None and kind == "dir":
            state = "same"                      # the file it removed is already gone: there is a folder there now
        elif is_(old, old_mode):
            state = "take"
        elif new is not None and kind == "dir":
            state, over_dir = "take", True      # allowed only when the keep itself empties that folder: checked below
        elif old and new and kind == "file" and "120000" not in (old_mode, new_mode):
            state = "merge"
        else:
            state = "clash"
        plan.append({"path": path, "status": status, "state": state, "old": old, "new": new,
                     "mode_changed": old_mode != new_mode, "over_dir": over_dir})
    # A file can only land where the way to it is made of real folders — or of files this same keep removes.
    removing = {r["path"] for r in plan if r["state"] == "take" and r["new"] is None}
    seen = {}
    for r in plan:
        if r["state"] not in ("take", "merge", "chmod"):
            continue
        for anc in _parents(r["path"]):
            k = seen.get(anc)
            if k is None:
                k = seen[anc] = _kind(base.root / anc)
            if k not in ("dir", "none") and anc not in removing:
                r["state"] = "clash"            # a file or a symlink stands where a folder is needed
                break
        if r["state"] == "take" and r["over_dir"]:
            top = base.root / r["path"]
            for dirpath, _dirnames, filenames in os.walk(top):
                rel_dir = os.path.relpath(dirpath, base.root).replace(os.sep, "/")
                links = [d for d in _dirnames if os.path.islink(os.path.join(dirpath, d))]
                if any(f"{rel_dir}/{fn}" not in removing for fn in filenames + links):
                    r["state"] = "clash"        # the folder still holds files of yours that the runner never saw
                    break
    return plan


def _merged(base, wt, row):
    """Line-merge the runner's change into the user's edited file. Returns bytes, or None on a conflict."""
    d = tempfile.mkdtemp(prefix="chode-merge-")
    try:
        ours, orig = os.path.join(d, "ours"), os.path.join(d, "base")
        shutil.copyfile(base.root / row["path"], ours)
        # the snapshot's version as it would be checked out here (same line endings as the files on disk)
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        p = subprocess.run(["git", "--git-dir", str(_inspector(base, wt)), "--work-tree", str(wt), "-c", "core.fsmonitor=false",
                            "cat-file", "--filters", f"--path={row['path']}", row["old"]], cwd=str(wt),
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60, **kw)
        if p.returncode != 0:
            return None
        Path(orig).write_bytes(p.stdout)
        m = subprocess.run(["git", "merge-file", "-p", ours, orig, str(Path(wt) / row["path"])], cwd=d,
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60, **kw)
        return m.stdout if m.returncode == 0 else None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _prune_up(root, folder, only=None):
    """Remove `folder` and its parents while they are empty (never `root`). `only`: just these (relative) folders."""
    root, folder = Path(root), Path(folder)
    while folder != root and root in folder.parents:
        if only is not None and folder.relative_to(root).as_posix() not in only:
            return
        try:
            os.rmdir(folder)                    # fails, and stops the climb, as soon as one still holds something
        except OSError:
            return
        folder = folder.parent


def _clear_folder(folder):
    """Remove a folder that holds nothing but empty folders. Raises OSError when a file is still in it."""
    for dirpath, _dirnames, filenames in os.walk(folder, topdown=False):
        if filenames:
            raise OSError(errno.ENOTEMPTY, "the folder still holds files", os.path.join(dirpath, filenames[0]))
        os.rmdir(dirpath)


LOCK_WAIT = 15              # seconds a keep or undo waits for another one on the same project


class _ProjectLock:
    """One keep or undo at a time per project. Two at once (two windows, the terminal and the Deck) would each
    check the files, then both write, and the undo records would describe neither result."""

    mutex = threading.RLock()                   # threads of one process (the Deck answers each click on its own)

    def __init__(self, base, wait=None):
        self.path = FLEET_DIR / project_key(base.root) / "keep.lock"
        self.wait = LOCK_WAIT if wait is None else wait

    def __enter__(self):
        self.mutex.acquire()
        try:
            return self._take()
        except BaseException:
            self.mutex.release()
            raise

    def _take(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        me = {"pid": os.getpid(), "token": _proc_token(os.getpid()), "heartbeat": time.time()}
        end = time.time() + self.wait
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(me))
                return self
            except FileExistsError:
                held = _read_json(self.path) or {}
                if held.get("pid") == me["pid"] or not _runner_alive(dict(held, heartbeat=time.time())):
                    try:
                        os.unlink(self.path)    # its holder is gone (or is this very process): take it over
                    except OSError:
                        pass
                    continue
                if time.time() > end:
                    raise FleetError(f"another keep or undo is working on this project right now (process {held.get('pid')}). "
                                     "Try again when it has finished")
                time.sleep(0.2)

    def __exit__(self, *exc):
        try:
            os.unlink(self.path)
        except OSError:
            pass
        self.mutex.release()
        return False


def _put_back(base, undo_dir, manifest, force=()):
    """Reverse a keep (finished or cut off part-way), last write first. A file is restored when it is still
    exactly what the keep left there, or is missing; one already back to what it was counts as restored; anything
    else has been edited since and is left alone. `force`: paths to restore whatever is there now (the file a
    failed keep was in the middle of writing). Returns (restored, skipped)."""
    files, root = manifest["files"], base.root
    made = set(manifest.get("dirs_made") or [])
    now = _now(base, [e["path"] for e in files])
    restored, skipped = [], []
    for e in reversed(files):
        target = root / e["path"]
        if any(_kind(root / anc) not in ("dir", "none") for anc in _parents(e["path"])):
            skipped.append(e["path"])           # the way there now leads through a file or a symlink: hands off
            continue
        kind = _kind(target)
        try:
            if kind == "dir" and e["path"] in made:
                _drop_made(root, target, made)  # folders the keep made here, emptied by the entries undone so far
                kind = _kind(target)
            cur = now[e["path"]] if kind == now[e["path"]][0] else (kind, None, None)
            if e["op"] == "chmod":
                if kind != "file":
                    skipped.append(e["path"])
                    continue
                os.chmod(target, e["mode"])
            elif _is(cur, e["was"], e["was_id"]) or (e["was"] == "dir" and kind in ("dir", "none")):
                # never written (the keep was cut off before it), or already put back; the folders the keep made
                # on the way to it still go
                if e["was"] == "none":
                    _prune_up(root, target.parent, only=made)
            elif (not _is(cur, e["now"], e["now_id"]) and e["path"] not in force
                  and not (kind == "none" and e["was"] in ("file", "link"))):
                skipped.append(e["path"])       # edited since the keep
                continue
            else:
                if kind in ("file", "link"):
                    target.unlink()
                if e["was"] == "none":
                    _prune_up(root, target.parent, only=made)
                elif e["was"] == "dir":
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if e["was"] == "link":
                        os.symlink(e["link"], target)
                    else:
                        shutil.copy2(Path(undo_dir) / e["backup"], target)
            restored.append(e["path"])
        except OSError:
            skipped.append(e["path"])
    for rel in sorted(made, key=lambda r: -r.count("/")):
        try:
            os.rmdir(root / rel)
        except OSError:
            pass
    for rel in manifest.get("dirs_removed") or []:      # empty folders of yours that stood where a file was put
        try:
            if all(_kind(root / anc) in ("dir", "none") for anc in _parents(rel) + [rel]):
                (root / rel).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    return restored, skipped


def _drop_made(root, folder, made):
    """Remove `folder` and the folders inside it — only those the keep itself made, and only while empty."""
    for dirpath, _dirnames, _filenames in os.walk(folder, topdown=False):
        if os.path.relpath(dirpath, root).replace(os.sep, "/") in made:
            try:
                os.rmdir(dirpath)
            except OSError:
                pass


def unfinished_keep(undo_dir):
    """The manifest of a keep that was cut off before it finished (the window was closed mid-write), or None."""
    m = _read_json(Path(undo_dir) / "manifest.json")
    return m if m and not m.get("done", True) else None


def keep(base, wt, undo_dir, tree=None, note=None):
    """Bring the runner's work into the project. All or nothing: when a file can't be merged, nothing is written.
    Returns {"ok", "applied": [paths], "merged": [paths], "conflicts": [paths], "error"}. `note` is stored with
    the undo record (which runner this was)."""
    with _ProjectLock(base):
        return _keep(base, wt, undo_dir, tree, note)


def _keep(base, wt, undo_dir, tree, note):
    wt, undo_dir = Path(wt), Path(undo_dir)
    fail = {"ok": False, "applied": [], "merged": [], "conflicts": [], "error": ""}
    left = unfinished_keep(undo_dir)
    if left:                                    # an earlier keep died half-way: put the project back first
        _r, skipped = _put_back(base, undo_dir, left)
        if skipped:
            return dict(fail, error="an earlier keep was cut off part-way, and these files have changed since, so they "
                                    "could not be put back: " + ", ".join(skipped[:8]) + ". Look at them, then keep again")
        shutil.rmtree(undo_dir, ignore_errors=True)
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
        return dict(fail, conflicts=sorted(conflicts))
    todo = [r for r in plan if r["state"] in ("take", "merge", "chmod")]
    removals = sorted((r for r in todo if r["state"] == "take" and r["new"] is None), key=lambda r: -r["path"].count("/"))
    order = removals + [r for r in todo if not (r["state"] == "take" and r["new"] is None)]    # deepest removals first
    earlier = _read_json(undo_dir / "manifest.json")
    if earlier and earlier.get("done", True):
        # The record of a keep that finished is the only way back to the files it replaced. It is never wiped
        # to make room for another keep: with nothing to do this one is already in, otherwise undo comes first.
        if not todo:
            return {"ok": True, "applied": [], "merged": [], "conflicts": [], "error": ""}
        return dict(fail, error="an earlier keep from this run is still in your project; `chode runs undo` first")
    if undo_dir.exists():
        shutil.rmtree(undo_dir, ignore_errors=True)
    undo_dir.mkdir(parents=True, exist_ok=True)
    was = _now(base, [r["path"] for r in order])
    files, made, emptied = [], [], []
    for i, r in enumerate(order):                # 1. write down what is there and what will be, before touching anything
        target, src = base.root / r["path"], wt / r["path"]
        e = {"path": r["path"], "op": "write", "was": was[r["path"]][0], "was_id": was[r["path"]][1], "backup": None}
        if e["was"] == "file":
            e["backup"] = f"{i:05d}"
            shutil.copy2(target, undo_dir / e["backup"])
        elif e["was"] == "link":
            e["link"] = os.readlink(target)
        if r["state"] == "chmod":
            e.update(op="chmod", mode=stat.S_IMODE(os.lstat(target).st_mode), now="file", now_id=e["was_id"])
        elif r["new"] is None:
            e.update(op="remove", now="none", now_id=None)
        elif r["state"] == "merge":
            tmp = undo_dir / f"merged-{i:05d}"
            tmp.write_bytes(merged[r["path"]])
            e.update(now="file", now_id=_git(["hash-object", f"--path={r['path']}", str(tmp)], base.root, git_dir=base.shadow,
                                             work_tree=base.root if base.shadow else None))
            tmp.unlink()
        else:
            e.update(now="link" if src.is_symlink() else "file", now_id=r["new"])
        if e["op"] == "write":
            for anc in _parents(r["path"]):
                if anc not in made and _kind(base.root / anc) != "dir":
                    made.append(anc)
            if e["was"] == "dir":               # the folders inside it go too: written down so undo brings them back
                for dirpath, _dn, _fn in os.walk(target):
                    emptied.append(os.path.relpath(dirpath, base.root).replace(os.sep, "/"))
        files.append(e)
    manifest = {"ts": time.time(), "done": False, "files": files, "dirs_made": made, "dirs_removed": emptied, "note": note}
    _write_json(undo_dir / "manifest.json", manifest)   # on disk BEFORE the first write: a keep cut off can be undone
    busy = None
    try:                                         # 2. write: removals first (a file may be making way for a folder)
        for r, e in zip(order, files):
            target, src = base.root / r["path"], wt / r["path"]
            busy = e["path"]
            if e["op"] == "chmod":
                os.chmod(target, stat.S_IMODE(os.lstat(src).st_mode))
                continue
            if e["op"] == "remove":
                if _kind(target) in ("file", "link"):
                    target.unlink()
                _prune_up(base.root, target.parent)
                continue
            k = _kind(target)
            if r["state"] == "merge":
                if k != "file":                  # it was a plain file a moment ago: something else is changing it
                    raise OSError(errno.EBUSY, "the file changed while it was being kept", str(target))
                target.write_bytes(merged[r["path"]])
                if r["mode_changed"]:
                    shutil.copymode(src, target)
                continue
            yours = stat.S_IMODE(os.lstat(target).st_mode) if k == "file" else None
            if k == "dir":
                _clear_folder(target)            # emptied by the removals above, or this stops right here
            elif k != "none":
                target.unlink()                  # never write THROUGH whatever is there (a symlink leads elsewhere)
            target.parent.mkdir(parents=True, exist_ok=True)
            if src.is_symlink():
                os.symlink(os.readlink(src), target)
            else:
                shutil.copy2(src, target)
                if yours is not None and not r["mode_changed"]:
                    os.chmod(target, yours)      # the runner didn't touch the mode: an exec bit you set stays yours
    except BaseException as ex:                  # a locked file, a full disk, Ctrl-C: put back what was written
        try:
            _r, skipped = _put_back(base, undo_dir, manifest, force=(busy,))
        except FleetError:
            skipped = ["?"]
        if not skipped:
            shutil.rmtree(undo_dir, ignore_errors=True)
        if not isinstance(ex, OSError):
            raise
        why = f"{ex.filename or ''}: {ex.strerror or ex}".strip(": ")
        if skipped:
            why += " — and not everything could be put back; `chode runs undo` tries again"
        return dict(fail, error=why, partial=bool(skipped))
    manifest["done"] = True
    _write_json(undo_dir / "manifest.json", manifest)
    return {"ok": True, "applied": [r["path"] for r in todo if r["state"] in ("take", "chmod")],
            "merged": sorted(merged), "conflicts": [], "error": ""}


def undo_keep(base, undo_dir):
    """Put back what `keep` replaced. A file edited since the keep is left alone and reported.
    Returns {"ok", "restored": [paths], "skipped": [paths]}."""
    undo_dir = Path(undo_dir)
    with _ProjectLock(base):
        manifest = _read_json(undo_dir / "manifest.json")
        if not manifest or "files" not in manifest:
            return {"ok": False, "restored": [], "skipped": []}
        restored, skipped = _put_back(base, undo_dir, manifest)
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
NOTHING_UNSEEN = {"files": [], "dirs": [], "repos": []}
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
    global _runner_rdir
    _runner_rdir = rdir
    ui = _event_ui_class()(rdir)
    ui.set(status="starting", pid=os.getpid(), token=_proc_token(os.getpid()), started=time.time(), ended=None,
           error="", waiting=None)
    ui.start_heartbeat()                    # from the first moment: a long setup command is not a dead runner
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
        cfg["fallbacks"] = False            # a runner is ONE brain: if it fails the runner fails; it never quietly
        cfg["plan_fallback"] = False        # sends the project to a different service than the one on its row
        cfg.setdefault("order", {})["auto_backup_hours"] = 0             # a runner's copy is not something to back up
        cfg.setdefault("publish", {})["autocommit"] = False
        cfg.setdefault("_project_keys", []).extend(["provider", "model", "mode", "intro"])   # this run's, never saved
        from .config import mark_runner
        mark_runner(cfg)                    # from here on, saving settings writes only what changed AFTER this line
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
        try:
            _kill_leftovers(rdir)           # a dev server one of its commands left running does not outlive it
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
    except (OSError, ValueError):
        return False
    try:                                    # finished but not yet collected by whoever started it: not running
        with open(f"/proc/{int(pid)}/stat", "rb") as fh:
            return fh.read().rsplit(b")", 1)[1].split()[0] != b"Z"
    except (OSError, IndexError):
        return True


def _proc_token(pid):
    """When this process started, as the system records it. It tells a runner apart from a stranger that was later
    handed the same pid. None when it can't be read (then only the pid itself can be compared)."""
    try:
        pid = int(pid)
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            k = ctypes.windll.kernel32
            k.OpenProcess.restype = wintypes.HANDLE
            k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k.GetProcessTimes.restype = wintypes.BOOL
            k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            h = k.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return None
            try:
                t = [wintypes.FILETIME() for _ in range(4)]
                if not k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
                    return None
                return f"{t[0].dwHighDateTime}-{t[0].dwLowDateTime}"
            finally:
                k.CloseHandle(h)
        try:
            with open(f"/proc/{pid}/stat", "rb") as fh:     # Linux: field 22, counted after the "(name)"
                return fh.read().rsplit(b")", 1)[1].split()[19].decode("ascii")
        except FileNotFoundError:
            if os.path.isdir("/proc/self"):
                return None                                 # /proc exists and the process doesn't: it is gone
        out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=10).stdout
        return " ".join(out.split()) or None
    except Exception:
        return None


NO_PROOF_AFTER = 120        # with no start time on record, a pid that has been silent this long is not trusted


def _runner_alive(st):
    """Is the process this state file names still the runner it was written by? A pid alone proves nothing (after
    a reboot it is somebody else's), so it must also have started when the runner did — or, where the start time
    was never recorded, have reported in recently: a live runner reports every two seconds."""
    pid = st.get("pid")
    if not _alive(pid):
        return False
    if st.get("token"):
        tok = _proc_token(pid)
        if tok:
            return tok == st["token"]       # the pid lives on; is it still ours?
    return time.time() - (st.get("heartbeat") or 0) < NO_PROOF_AFTER


def _ps():
    """[(pid, parent pid, process group)] of everything running (POSIX)."""
    out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,pgid="], capture_output=True, text=True, timeout=15).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3 and all(x.isdigit() for x in parts):
            rows.append(tuple(int(x) for x in parts))
    return rows


def _descendants(pid):
    """[(pid, token)] of everything `pid` started, directly or not, that is running right now (POSIX)."""
    try:
        kids = {}
        for p, pp, _g in _ps():
            kids.setdefault(pp, []).append(p)
        out, todo = [], [int(pid)]
        while todo:
            for k in kids.get(todo.pop(), []):
                out.append((k, _proc_token(k)))
                todo.append(k)
        return out
    except Exception:
        return []


def _kill_proc(pid, token, own=()):
    """Kill one process we can prove is still the one we saw (and its group, when the group is one of ours)."""
    if not token or _proc_token(pid) != token:
        return
    try:
        g = os.getpgid(pid)
        if g == pid or g in own:
            os.killpg(g, signal.SIGKILL)
        else:
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def _kill(pid, proc=None):
    """Stop a runner and everything it started. Asks first (the agent loop unwinds), then insists."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, timeout=30,
                       creationflags=0x08000000)
        if proc is not None:
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
        return
    pid = int(pid)
    started = _descendants(pid)             # its commands run in sessions of their own: note them while it lives
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
    for _ in range(40):
        if (proc.poll() is not None) if proc is not None else not _alive(pid):
            break
        time.sleep(0.1)
    try:
        os.killpg(pid, signal.SIGKILL)      # the runner leads its own group: whatever is left of it goes too
    except OSError:
        pass
    if proc is not None:
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
    own = {p for p, _t in started} | {pid}
    for p, tok in started:
        _kill_proc(p, tok, own)


_runner_rdir = None         # set inside a runner process: where it records what its commands left running


def note_leftovers(pgid):
    """Called by the shell tool inside a runner after a command returns. A command can leave something running
    (`npm run dev > /dev/null &`); it is written down now, while it is provably that command's, so that stopping,
    finishing or dropping the runner can end it later."""
    if os.name == "nt" or _runner_rdir is None:
        return
    try:
        os.killpg(pgid, 0)
    except OSError:
        return                              # nothing left behind
    try:
        left = [{"pid": p, "token": _proc_token(p)} for p, _pp, g in _ps() if g == pgid]
        left = [e for e in left if e["token"]]
        if left:
            f = Path(_runner_rdir) / "procs.json"
            _write_json(f, (_read_json(f, []) or []) + left)
    except Exception:
        pass


def _kill_leftovers(rdir):
    f = Path(rdir) / "procs.json"
    rows = _read_json(f, []) or []
    for e in rows:
        _kill_proc(e.get("pid"), e.get("token"))
    if rows:
        try:
            f.unlink()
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
            if (p is None or p.poll() is not None) and not _runner_alive(st):
                st["status"] = "lost"
        for p in list(_procs.values()):     # reap
            p.poll()
        return st

    def worktree(self, n):
        w = self.spec(n).get("worktree")
        return Path(w) if w and Path(w).is_dir() else None

    def _look(self, n, fresh=False):
        """(changes, unseen) of runner n, cached until it says or does something new."""
        wt = self.worktree(n)
        if not wt:
            return self._cache.get(n, (None, [], NOTHING_UNSEEN))[1:]
        ev = self.dir / str(n) / "events.jsonl"
        status = self.state(n).get("status")
        stamp = (ev.stat().st_size if ev.exists() else 0, status)
        hit = self._cache.get(n)
        if hit and hit[0] == stamp and not fresh:
            return hit[1:]
        left = []
        tree = result_tree(self.base, wt, left)  # a failure here must be seen: it is NOT "no changes"
        rows = changes(self.base, wt, tree)
        # what a diff can't show only matters once the runner has stopped (it decides whether anything is cleared)
        un = unseen(self.base, wt, tree, self.meta.get("nested") or (), left) if status not in LIVE else NOTHING_UNSEEN
        self._cache[n] = (stamp, rows, un)
        return rows, un

    def changes(self, n, fresh=False):
        return self._look(n, fresh)[0]

    def unseen(self, n, fresh=False):
        """What runner n left that its diff can't show: {"files", "dirs", "repos"} (see fleet.unseen)."""
        return self._look(n, fresh)[1]

    def summary(self, n, with_changes=True):
        sp, st = self.spec(n), self.state(n)
        rows, un, unread = [], NOTHING_UNSEEN, ""
        if with_changes:
            try:
                rows, un = self._look(n)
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
                "kept": self.meta.get("kept") == n, "gone": self.worktree(n) is None, "unread": unread,
                # a short view for the board and the Deck; `Run.unseen(n)` has every name
                "unseen": {k: un[k][:20] for k in ("files", "dirs", "repos")},
                "hidden": len(un["files"]) + len(un["repos"])}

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
        f = self.dir / str(n) / "state.json"
        fresh = {**(_read_json(f, {}) or {}), "status": "starting", "heartbeat": time.time(), "ended": None, "error": "",
                 "waiting": None, "pid": None, "token": None}       # the last process's pid is nobody's now
        _write_json(f, fresh)
        p = _spawn(self.dir, n, sp["cwd"])
        now = _read_json(f, {}) or {}
        if not now.get("pid"):                  # so a stop from any window can find it before it has said a word
            _write_json(f, {**fresh, **now, "pid": p.pid, "token": _proc_token(p.pid)})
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
        """Stop runner n and whatever it started. True once it is really gone (and only then is it marked Stopped)."""
        st = self.state(n)
        if st["status"] not in LIVE:
            _kill_leftovers(self.dir / str(n))
            return False
        p = _procs.get((str(self.dir), int(n)))
        if p is not None and p.poll() is not None:
            _procs.pop((str(self.dir), int(n)), None)   # ours ended long ago; whoever runs now was started elsewhere,
            p = None                                    # and is found through the state file, never through this pid
        end = time.time() + 3
        while p is None and not st.get("pid") and time.time() < end:    # started a moment ago, from another window
            time.sleep(0.1)
            st = self.state(n)
        pid = p.pid if p is not None else st.get("pid")
        ours = p is not None and p.poll() is None
        if ours or (pid and _runner_alive(st)):     # a pid read from disk is signalled only if it is still that runner
            _kill(pid, p)
        _kill_leftovers(self.dir / str(n))
        if (p.poll() is None) if p is not None else bool(pid and _runner_alive(st)):
            return False                            # still there (it could not be stopped): don't call it stopped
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
        earlier = _read_json(self._undo_dir() / "manifest.json")
        if earlier and earlier.get("done", True):
            # the record on disk decides, not run.json: a keep can finish a moment before its note is written
            who = self.meta.get("kept") or (earlier.get("note") or {}).get("runner")
            if who and not self.meta.get("kept"):
                self.meta["kept"] = who
                _write_json(self.dir / "run.json", self.meta)
            raise FleetError(f"runner {who or '?'} was already kept from this run — undo that first if you want this one instead")
        r = keep(self.base, wt, self._undo_dir(), tree=result_tree(self.base, wt), note={"runner": n})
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

    def drop(self, n, force=False):
        """Discard a runner: its diff — and the ignored files a diff can't carry — are parked in the trash, then
        its copy goes away. Returns where they were parked (None when it had changed nothing)."""
        if self.state(n)["status"] in LIVE and not self.stop(n):
            raise FleetError(f"runner {n} was NOT dropped: it is still running and could not be stopped")
        _kill_leftovers(self.dir / str(n))
        wt = self.worktree(n)
        sp = self.spec(n)
        parked = None
        if wt:
            trash = self.dir.parent / "trash"
            try:
                left = []
                tree = result_tree(self.base, wt, left)
                found = unseen(self.base, wt, tree, self.meta.get("nested") or (), left)
                extra = park_unseen(self.base, wt, trash / f"{self.id}-{n}.files", found, force=force)
                if found.get("unparked"):
                    self.unparked = getattr(self, "unparked", []) + [(n, found["unparked"])]
                parked = str(trash / f"{self.id}-{n}.patch")
                if not park(self.base, wt, parked, tree):
                    parked = extra
            except (FleetError, OSError) as e:  # its changes could not be saved, so its copy stays where it is
                raise FleetError(f"runner {n} was NOT dropped: its changes could not be parked ({e}). "
                                 f"Its copy is untouched: {wt}")
            remove_copy(self.base, wt, sp.get("ref", ""))
        else:                                   # the folder is already gone: leave nothing of it behind either
            if sp.get("worktree"):
                _rmtree(_insp(_ours(sp["worktree"])))
            if sp.get("ref"):
                self.base.git(["update-ref", "-d", f"refs/chode/keep/{sp['ref']}"], check=False)
        self._cache.pop(n, None)
        return parked

    def drop_all(self, force=False):
        """Drop every runner that can be dropped safely. Returns where each one's changes were parked (None = had
        none); a runner whose changes can't be parked keeps its copy and is reported in `self.undropped`."""
        out, self.undropped = [], []
        self.clear_orphans()
        for n in self.numbers():
            if self.worktree(n):
                try:
                    out.append(self.drop(n, force=force))
                except FleetError as e:
                    self.undropped.append((n, str(e)))
        return out

    # -- a run that was cut off while its copies were being made --
    def orphans(self):
        """Copies this run made (or began to make) that never became runners."""
        have = set(self.numbers())
        return [c for c in self.meta.get("copies") or [] if c.get("n") not in have]

    def abandoned(self):
        """True when whoever was preparing this run died before any runner could start: nothing in it is work."""
        maker = self.meta.get("maker")
        return bool(maker) and not self.meta.get("ready", True) and not _runner_alive(maker)

    def clear_orphans(self):
        for c in self.orphans():
            try:
                remove_copy(self.base, c["worktree"], c.get("ref", ""))
            except FleetError:
                pass

    def discard(self):
        """Remove an abandoned run completely: half-made copies, hidden refs, and its folder."""
        for c in self.meta.get("copies") or []:
            try:
                remove_copy(self.base, c["worktree"], c.get("ref", ""))
            except FleetError:
                pass
        shutil.rmtree(self.dir, ignore_errors=True)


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
    todo = [(i, e, WT_DIR / f"{project_key(base.root)[:6]}-{rid}-{i}", f"{rid}-{i}") for i, e in enumerate(entries, 1)]
    meta = {"id": rid, "kind": kind, "task": label or entries[0]["task"], "created": time.time(), "base": base.to_dict(),
            "kept": None, "nested": sorted(set(nested_repos(base) + list(base.left_out))), "ready": False,
            "maker": {"pid": os.getpid(), "token": _proc_token(os.getpid())},
            "copies": [{"n": i, "worktree": str(wt), "ref": ref} for i, _e, wt, ref in todo]}
    # Written BEFORE the first copy exists: if this window dies while the copies are being made, the next
    # `chode runs` finds the half-made run and clears it away, instead of leaking folders nobody lists.
    _write_json(rdir / "run.json", meta)
    try:
        for i, e, wt, ref in todo:
            start = add_copy(base, wt, ref, copy=copy)
            d = rdir / str(i)
            d.mkdir()
            _write_json(d / "state.json", {"status": "queued"})
            _write_json(d / "spec.json", {"n": i, "task": e["task"], "hint": e.get("hint", ""), "provider": e.get("provider"),
                                          "model": e.get("model"), "mode": e.get("mode"), "overrides": e.get("overrides") or {},
                                          "ref": ref, "worktree": str(wt), "cwd": str(start), "setup": setup, "cont": False})
    except BaseException:
        for _i, _e, wt, ref in todo:
            try:
                remove_copy(base, wt, ref)
            except FleetError:
                pass
        shutil.rmtree(rdir, ignore_errors=True)
        raise
    meta.pop("maker")
    meta["ready"] = True
    _write_json(rdir / "run.json", meta)
    return Run(rdir)


def list_runs(cwd=None, home=None):
    """This project's runs, newest first. (`home` skips working out where the project's runs live.)"""
    home = home or runs_home(cwd)
    if not home.is_dir():
        return []
    out = []
    for d in home.iterdir():
        if not (d.is_dir() and (d / "run.json").exists()):
            continue
        r = Run(d)
        if not r.base:
            continue
        if r.abandoned():                       # its maker died before a single runner started: nothing in it is work
            r.discard()
            continue
        out.append(r)
    return sorted(out, key=lambda r: r.meta.get("created", 0), reverse=True)


def find_run(cwd=None, rid=None):
    runs = list_runs(cwd)
    if rid:
        return next((r for r in runs if r.id == rid), None)
    return runs[0] if runs else None
