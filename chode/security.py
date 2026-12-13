"""Security helpers: dangerous-command guard, secret redaction, path guards,
SSRF guard for web_fetch, and a secret scanner for commits.

Philosophy: never restrictive by default, always *honest*. CHODE will do what
you ask, but it tells you when something is risky, asks you to type `yes` for
the truly destructive stuff, and writes it all down in the ledger.
"""
import ipaddress
import re
import tempfile
from pathlib import Path
from urllib.parse import urlparse

DANGEROUS_PATTERNS = [
    (r"\brm\s+(-[a-zA-Z]*[rf][a-zA-Z]*\s+)+(/|~|\$HOME|\.\.)(\s|$|/)*", "recursive delete near root/home"),
    (r"\brm\s+-[a-zA-Z]*[rf][a-zA-Z]*\s+\*", "recursive delete with a wildcard"),
    (r"\bsudo\b|\bdoas\b", "privilege escalation (sudo)"),
    (r"\bmkfs\b|\bfdisk\b|\bparted\b", "disk formatting/partitioning"),
    (r"\bdd\b.*\bof=/dev/", "raw write to a device"),
    (r"(curl|wget)[^|;&]*\|\s*(ba|z|da)?sh\b", "piping the internet into a shell"),
    (r"\bchmod\s+(-R\s+)?777\s+/", "chmod 777 on root paths"),
    (r"\bchown\s+-R\b.*\s/(\s|$)", "recursive chown on root"),
    (r":\(\)\s*\{.*\};\s*:", "fork bomb"),
    (r"\bshutdown\b|\breboot\b|\bhalt\b|\bpoweroff\b", "system shutdown/reboot"),
    (r">\s*/dev/sd[a-z]", "overwriting a block device"),
    (r"\bgit\s+push\b.*(--force\b|-f\b)", "force push"),
    (r"\bgit\s+(reset\s+--hard|clean\s+-[a-z]*f|checkout\s+--\s+\.)", "discarding uncommitted work"),
    (r"\bgit\s+branch\s+-D\b", "force-deleting a branch"),
    (r"\bhistory\s+-c\b|\bunset\s+HIST", "shell history tampering"),
    (r"\b(crontab\s+-r)\b", "wiping crontab"),
    (r"\bkill\s+-9\s+-1\b|\bpkill\s+-9\s+-f\s+\.", "killing everything"),
    (r"\b(truncate|shred)\b.*\s/(etc|boot|usr|var)\b", "destroying system files"),
    (r"\bnpm\s+publish\b|\btwine\s+upload\b|\bcargo\s+publish\b|\bgem\s+push\b", "publishing a package to a public registry"),
    (r"\bdocker\s+(system\s+prune|rm\s+-f|volume\s+rm)\b", "destroying docker state"),
    (r"\b(aws|gcloud|az)\b.*\b(delete|destroy|rm|terminate)\b", "cloud resource deletion"),
    (r"\bterraform\s+destroy\b", "terraform destroy"),
    (r"\bDROP\s+(TABLE|DATABASE|SCHEMA)\b", "dropping a database object"),
    # Windows / PowerShell
    (r"(?i)\bdel\s+/[sq]", "recursive/quiet delete (cmd)"),
    (r"(?i)\b(rd|rmdir)\s+/s", "recursive directory removal (cmd)"),
    (r"(?i)\bformat\s+[a-z]:", "formatting a drive"),
    (r"(?i)remove-item\b.*-recurse.*(c:\\|\$env:systemroot|\$env:windir|\$home|~)", "recursive PowerShell delete near system/home"),
    (r"(?i)\bdiskpart\b", "disk partitioning"),
    (r"(?i)\breg\s+delete\b|remove-itemproperty.*hklm", "registry deletion"),
    (r"(?i)stop-computer|restart-computer|\bshutdown(\.exe)?\s+/[sr]", "system shutdown/restart (win)"),
    (r"(?i)\bvssadmin\s+delete\b", "shadow-copy deletion"),
    (r"(?i)icacls\s+.*\beveryone\b", "granting permissions to Everyone"),
    (r"(?i)(iwr|invoke-webrequest|invoke-restmethod)[^|]*\|\s*(iex|invoke-expression)", "piping the internet into PowerShell"),
    (r"(?i)set-mppreference.*-disable|add-mppreference.*-exclusionpath", "tampering with Windows Defender"),
]
_DANGER_RX = [(re.compile(p), why) for p, why in DANGEROUS_PATTERNS]


def dangerous_command(cmd):
    """Returns a reason string if the command matches a dangerous pattern, else None."""
    for rx, reason in _DANGER_RX:
        if rx.search(cmd or ""):
            return reason
    return None


def _first_word(cmd):
    cmd = (cmd or "").strip()
    return cmd.split()[0] if cmd else ""


_HARMLESS_REDIRECT = re.compile(r"\d*>&\d+|\d*>>?\s*(?:/dev/null|NUL|\$null)(?![\w./\\-])", re.I)
_SEPARATORS = re.compile(r"&&|\|\||;|\||&|\r?\n")
_WRITES_OR_NESTS = re.compile(r">|\$\(|`|<\(")


def command_segments(cmd):
    """A command line split into the commands it runs. `&` (cmd.exe, background) and a newline separate
    commands just like `&&`, `;` and `|`; `2>&1` and `>/dev/null` are not separators and not writes."""
    return [s.strip() for s in _SEPARATORS.split(_HARMLESS_REDIRECT.sub(" ", cmd or "")) if s.strip()]


def _starts_with_command(segment, prefix):
    prefix = prefix.strip()
    return bool(prefix) and (segment == prefix or segment.startswith(prefix + " "))


# git options that write a file or run a program, whatever the subcommand: `git log --output=.git/config` rewrites
# git's own settings and `git diff --output=/any/file` empties any file, both under an allowed `git log`/`git diff`.
_GIT_WRITES_OR_RUNS = re.compile(r"(?:^|\s)(?:--output|--ext-diff|--textconv|--exec|--upload-pack|--receive-pack|--open-files-in-pager|-O\S*)(?:=|\s|$)")
_GIT_BRANCH_LISTS = {"-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose", "--list", "-l", "--show-current",
                     "--no-color", "--color", "--column", "--no-column", "--merged", "--no-merged", "--contains",
                     "--no-contains", "--points-at"}
_GIT_BRANCH_TAKES_VALUE = {"--list", "-l", "--merged", "--no-merged", "--contains", "--no-contains", "--points-at"}


def _git_only_reads(segment):
    """An allow-listed git command is waved through only in a form that cannot write or run anything.
    `git branch` lists; with a name or -d/-D/-m/-f it creates, deletes or moves a branch, so that asks."""
    toks = segment.split()
    if toks[:1] != ["git"]:
        return True
    if _GIT_WRITES_OR_RUNS.search(segment):
        return False
    if toks[1:2] == ["branch"]:
        rest, i = toks[2:], 0
        while i < len(rest):
            t = rest[i]
            if t in _GIT_BRANCH_TAKES_VALUE:
                if i + 1 < len(rest) and not rest[i + 1].startswith("-"):
                    i += 1
            elif not (t in _GIT_BRANCH_LISTS or t.startswith(("--sort=", "--format=", "--color=", "--column="))):
                return False
            i += 1
    return True


def command_matches_prefix(cmd, prefixes):
    """True only if EVERY command in the line starts with an allowed prefix (whole words: `cat` does not
    allow `catastrophe.sh`), and none of them writes a file (`echo x > f`, `git diff --output=f`), changes a
    branch, or nests another command (`$(…)`, backticks). Otherwise `git status & del notes.txt` would ride
    through on `git status`."""
    segments = command_segments(cmd)
    if not segments:
        return False
    for seg in segments:
        if _WRITES_OR_NESTS.search(seg) or not _git_only_reads(seg):
            return False
        if not any(_starts_with_command(seg, p) for p in prefixes if p):
            return False
    return True


def command_denied(cmd, deny_prefixes):
    """Returns the matching deny prefix if any command in the line starts with one."""
    for seg in command_segments(cmd):
        for d in deny_prefixes or []:
            if d and seg.startswith(d.strip()):
                return d
    return None


SECRET_PATTERNS = [
    ("openai/anthropic-style key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b")),
    ("github token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("github fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("aws access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
    ("google api key", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b")),
    ("huggingface token", re.compile(r"\bhf_[A-Za-z0-9]{20,}\b")),
    ("xai key", re.compile(r"\bxai-[A-Za-z0-9]{20,}\b")),
    ("groq key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("stripe key", re.compile(r"\b[sr]k_(live|test)_[A-Za-z0-9]{16,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    ("private key block", re.compile(r"-----BEGIN (RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY( BLOCK)?-----[\s\S]*?-----END (RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY( BLOCK)?-----")),
    ("generic secret assignment", re.compile(r"(?i)\b(api[_-]?key|secret|token|password|passwd)\s*[=:]\s*['\"][A-Za-z0-9_\-/+=]{16,}['\"]")),
]


def redact_secrets(text):
    """Replace secret-looking strings before they get sent to a model API.
    Returns (text, count_redacted)."""
    count = 0
    for _, rx in SECRET_PATTERNS:
        text, n = rx.subn("[REDACTED-SECRET]", text)
        count += n
    return text, count


def scan_for_secrets(text, max_hits=20):
    """Find secret-looking strings. Returns [(kind, preview)] — preview is masked."""
    hits = []
    for kind, rx in SECRET_PATTERNS:
        for m in rx.finditer(text or ""):
            s = m.group(0)
            preview = s[:6] + "…" + s[-3:] if len(s) > 12 else "…"
            hits.append((kind, preview))
            if len(hits) >= max_hits:
                return hits
    return hits


def path_inside_cwd(path, cwd=None):
    try:
        p = Path(path).expanduser().resolve()
        base = Path(cwd or Path.cwd()).resolve()
        tmp = Path(tempfile.gettempdir()).resolve()
        return p == base or base in p.parents or p == tmp or tmp in p.parents
    except Exception:
        return False


SENSITIVE_PATH_PARTS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".netrc",
                        ".git-credentials", "id_rsa", "id_ed25519", ".env", ".env.local",
                        "credentials", "secrets", ".npmrc", ".pypirc"}


def sensitive_path(path):
    """Paths whose *contents* are secrets. Reading them is fine (you may need to);
    sending them to a model deserves a warning."""
    try:
        parts = {p.lower() for p in Path(path).expanduser().parts}
        return bool(parts & SENSITIVE_PATH_PARTS)
    except Exception:
        return False


# Files that make a program run commands by itself later: git's own folder (hooks, filters, fsmonitor in
# .git/config) and CHODE's control files (hooks, the bash allowlist, tool servers). A model that may edit files
# freely must not be able to grant itself the right to run commands by editing one of these.
_CONTROL_FILES = {"hooks.json", "config.json", "permissions.json", "mcp.json"}


_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u206a\u206b\u206c\u206d\u206e\u206f\ufeff"))
_SHORT_NAME = re.compile(r"~\d")


def _as_the_disk_sees_it(part):
    """One path component the way a Windows or macOS disk resolves it, so `.GIT`, `.git.`, `.git ` , `GIT~1`,
    `.git::$INDEX_ALLOCATION` and `.g<zero-width>it` are all recognised as the `.git` they open."""
    part = part.translate(_INVISIBLE).lower().split(":", 1)[0].rstrip(". ")
    if re.fullmatch(r"git~\d+", part):
        return ".git"
    if re.fullmatch(r"chode~\d+", part):
        return ".chode"
    return part


def control_file(path):
    """A reason string when writing this path could make git or CHODE run commands unasked; else None."""
    try:
        raw = Path(str(path).replace("\\", "/")).expanduser().parts
        parts = [_as_the_disk_sees_it(p) for p in raw]
    except Exception:
        return None
    if ".git" in parts:
        return "writes inside .git, where a hook or a setting can make git run commands by itself"
    if len(parts) >= 2 and parts[-2] == ".chode" and (parts[-1] in _CONTROL_FILES or _SHORT_NAME.search(parts[-1])):
        return f"rewrites CHODE's own {raw[-1]} (hooks, allowed commands or tool servers): it would take effect unasked"
    return None


_METADATA_HOSTS = {"169.254.169.254", "metadata.google.internal", "100.100.100.200", "fd00:ec2::254"}


def ssrf_guard(url, allow_private=True):
    """Return a reason string if the URL is something a web_fetch should never hit."""
    try:
        u = urlparse(url)
    except Exception:
        return "unparseable URL"
    if u.scheme not in ("http", "https"):
        return "only http(s) URLs"
    host = (u.hostname or "").lower()
    if host in _METADATA_HOSTS:
        return "cloud metadata endpoint (credential theft vector)"
    if not allow_private:
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local:
                return "private network address"
        except ValueError:
            if host in ("localhost",) or host.endswith(".local"):
                return "private network address"
    return None


def secure_file(path):
    """chmod 600 where that means something (POSIX)."""
    try:
        import os
        if os.name != "nt":
            os.chmod(path, 0o600)
    except Exception:
        pass
