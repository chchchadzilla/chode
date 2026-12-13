"""`chode privacy` and `chode uninstall`: what CHODE talks to, what it keeps, and how to take it all away.

Everything `privacy` prints is worked out from the live config, not written by hand, so it cannot drift from what
the code does. CHODE has no telemetry, no update check and no account; the only addresses in the source are the
model providers in config.py, three image APIs in banner.py and GitHub's repo API in publish.py.
"""
import ipaddress
import json
import os
import shutil
import sys
from pathlib import Path
from urllib.parse import urlparse

from .config import KEYLESS, PROVIDERS, api_key_for
from .paths import CONFIG_DIR
from .ui import bold, cyan, dim, green, red, yellow, yesno

LOCAL = ("ollama", "lmstudio", "local")
COMMUNITY = ("pollinations",)
IMAGE_APIS = {"openai": "api.openai.com", "gemini": "generativelanguage.googleapis.com", "xai": "api.x.ai"}


def provider_url(cfg, provider):
    return ((cfg.get("base_urls") or {}).get(provider) or PROVIDERS[provider][1]).rstrip("/")


def on_this_computer(url):
    """True only when the address itself is this computer (localhost, 127.x.x.x, ::1). The provider's NAME proves
    nothing: `ollama` or `local` pointed at another machine sends everything to that machine."""
    host = (urlparse(url).hostname or "").lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _on_your_network(url):
    try:
        return ipaddress.ip_address((urlparse(url).hostname or "")).is_private
    except ValueError:
        return (urlparse(url).hostname or "").lower().endswith((".local", ".lan", ".home", ".internal"))


def _where(cfg, provider):
    """One plain line saying where a brain's traffic goes."""
    style = PROVIDERS[provider][0]
    if style == "plan":
        from .plans import PLAN_CLIS
        cli = PLAN_CLIS.get(provider, (None,))[0] or "your own command"
        return f"runs the `{cli}` program on this computer; that program talks to its own maker, with your sign-in"
    url = provider_url(cfg, provider)
    if on_this_computer(url):
        return f"{url}   (this computer: nothing leaves it)"
    if provider in COMMUNITY:
        return f"{url}   (a free community service, no key: treat it as public)"
    if provider in LOCAL:
        return f"{url}   " + yellow("(NOT this computer: your config points it at "
                                    + ("another machine on your network" if _on_your_network(url) else "a server elsewhere") + ")")
    return url


def destinations(cfg):
    """{"brain": (provider, where), "fallbacks": [(provider, where)], "mcp": [(name, where)], "images": [host]}"""
    from . import lifeline
    cur = cfg.get("provider") or ""
    out = {"brain": (cur, _where(cfg, cur)) if cur in PROVIDERS else (cur, "not set up yet"), "fallbacks": [], "mcp": [], "images": []}
    try:
        for p, _m in lifeline.ladder(cfg, exclude=(cur,)):
            out["fallbacks"].append((p, _where(cfg, p)))
    except Exception:
        pass
    for name, spec in (cfg.get("mcp_servers") or {}).items():
        if isinstance(spec, dict):
            where = spec.get("url") or ("runs `" + " ".join([str(spec.get("command", "?"))] + [str(a) for a in (spec.get("args") or [])][:3]) + "` on this computer")
            out["mcp"].append((name, where))
    out["images"] = [host for p, host in IMAGE_APIS.items() if api_key_for(cfg, p)]
    return out


def report(cfg):
    d = destinations(cfg)
    L = [bold("\n  🔒 what CHODE talks to, on this computer, with this config\n"),
         "  No telemetry. No analytics, no crash reports, no update check, no account.",
         "  CHODE contacts an address only to do something you asked for:\n",
         bold("  the brain you chose"),
         f"    {d['brain'][0] or '(none)':<14} {d['brain'][1]}"]
    if d["fallbacks"]:
        L += ["", bold("  if that brain does not answer, the lifeline may try these, in this order") + dim("   (off: /config fallbacks false)")]
        L += [f"    {p:<14} {w}" for p, w in d["fallbacks"]]
    elif cfg.get("fallbacks") in (False, "off"):
        L += ["", dim("  fallbacks are off: no other brain is ever tried")]
    probes = [provider_url(cfg, p) for p in LOCAL]
    here, away = [u for u in probes if on_this_computer(u)], [u for u in probes if not on_this_computer(u)]
    if here:
        L += ["", bold("  looked for on this computer only") + dim("   (to see whether a local model is running)"), "    " + " · ".join(here)]
    if away:
        L += ["", bold("  also looked for, because your config points there") + dim("   (not this computer)"), "    " + " · ".join(away)]
    if d["mcp"]:
        L += ["", bold("  tool servers you added (MCP)")] + [f"    {n:<14} {w}" for n, w in d["mcp"]]
    L += ["", bold("  only when you use the feature"),
          "    web_fetch      a page the brain asks to read; it asks you first unless you chose yolo mode",
          "    /ship /release your own git remote, and api.github.com to create a repo or a release",
          "    images         " + (", ".join(d["images"]) if d["images"] else "nothing: no image key is set, so banners are drawn on this computer"),
          "    skills add     the git address you type",
          "    race · side    one brain per runner: the one you are on, then the others YOU set up.",
          "                   A runner never switches brains: if its brain fails, that runner fails. The free",
          "                   community model is used only when it is the brain you are on, or you name it (--with).",
          "", bold("  what is sent to a brain"),
          "    your messages, and the files and command output it reads while working. "
          + ("Values that look like keys or passwords are blanked first." if cfg.get("redact_secrets", True) else yellow("Secret redaction is OFF (redact_secrets).")),
          "", bold("  what stays on this computer"),
          f"    {CONFIG_DIR}   config (with any keys you entered), sessions, memory, backups, the ledger, runners' copies",
          "", dim("  Check it yourself: the addresses come from chode/config.py, chode/banner.py and chode/publish.py."),
          dim("  The Deck's page loads nothing from the internet and talks only to 127.0.0.1."), ""]
    return "\n".join(L)


# --------------------------------------------------------------------------
# uninstall
# --------------------------------------------------------------------------

def _size(path):
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for fn in files:
            try:
                total += os.lstat(os.path.join(dirpath, fn)).st_size
            except OSError:
                pass
    return total


def _mb(n):
    return f"{n / 1e6:.1f} MB" if n >= 1e5 else f"{max(1, n // 1000)} KB"


def install_record():
    """What the installer wrote down (shortcuts it made), or {}."""
    try:
        data = json.loads((CONFIG_DIR / "installed.json").read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _same_file(a, b):
    try:
        return bool(a and b) and os.path.samefile(a, b)
    except OSError:
        return False


def _python_words():
    """The shortest thing to type that runs THIS Python: its bare name when that is what the name finds, else its
    full path (quoted; with PowerShell's `&` on Windows, where a quoted path alone is not a command)."""
    exe = sys.executable or "python"
    for name in ("python", "python3"):
        if _same_path(shutil.which(name), exe):
            return name
    return f'& "{exe}"' if os.name == "nt" else f'"{exe}"'


def _same_path(a, b):
    """The same path as written, links NOT followed: a virtual environment's `python` is a link to the system's
    Python, and it is the environment's one that holds the package."""
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def how_installed():
    """(kind, what removes the program) — kind is 'checkout' (a folder, not a package), 'pipx', 'own' (the private
    environment install.sh makes where the system's Python is locked), 'venv' (some other virtual environment)
    or 'pip'. The second item is a command to paste, or for a checkout the folder to delete."""
    here = Path(__file__).resolve().parent
    try:
        from importlib import metadata
        dist = metadata.distribution("chode")
        inside = Path(str(dist.locate_file("chode"))).resolve() == here
    except Exception:
        inside = False
    if not inside:
        return "checkout", str(here.parent)
    if "pipx" in str(here).replace("\\", "/").lower().split("/"):
        return "pipx", "pipx uninstall chode"
    prefix = Path(sys.prefix)
    if sys.prefix != getattr(sys, "base_prefix", sys.prefix):
        own = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "chode"
        if os.name != "nt" and _same_file(prefix, own / "venv"):
            # `pip uninstall` with the system's Python would do nothing here: the package lives in this folder
            link = Path.home() / ".local" / "bin" / "chode"
            return "own", f'rm -rf "{own}"' + (f' "{link}"' if link.is_symlink() else "")
        return "venv", f"{_python_words()} -m pip uninstall -y chode"
    return "pip", f"{_python_words()} -m pip uninstall -y chode"


def _own_shortcut(p):
    """Only a shortcut the installer could have made: a shortcut file named CHODE. The list in installed.json is
    a file anyone can edit; it must never be a way to delete some other file."""
    try:
        p = Path(p)
        return p.suffix.lower() in (".lnk", ".desktop", ".command") and p.stem.lower() == "chode" and p.is_file()
    except (OSError, ValueError):
        return False


# everything CHODE itself puts in its home folder; nothing else in there is ever deleted
OWN_ENTRIES = ("config.json", "config.json.tmp", "installed.json", "sessions", "checkpoints", "skills", "commands", "agents",
               "memory", "backups", "ledger.jsonl", "CONSCIENCE.md", "CHODE.md", "fleet", "wt", "bridge", "cans.json", ".w")


def _wipe_home(home):
    """Delete CHODE's own files from its home folder, then the folder itself if nothing else is in it.
    Returns (what was deleted, [names left alone because they are not CHODE's])."""
    real = home.resolve()                       # ~/.chode may be a link to another disk: its target holds the files
    for name in OWN_ENTRIES + tuple(p.name for p in real.glob("config.json.*")):
        target = real / name
        try:
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target, ignore_errors=True)
            elif os.path.lexists(target):
                target.unlink()
        except OSError:
            pass
    left = sorted(p.name for p in real.iterdir()) if real.is_dir() else []
    if not left:
        try:
            real.rmdir()
            if home.is_symlink():
                home.unlink()
        except OSError:
            pass
    return (str(home) if home == real else f"{real} (where {home} points)"), left


def uninstall(cfg, argv=(), ask=yesno, out=print):
    """Walk the user through removing CHODE. Deletes only what they agree to. Returns the lines of what was done."""
    yes = "--yes" in argv or "-y" in argv
    keep_data = "--keep-data" in argv
    interactive = sys.stdin.isatty() and not yes
    rec = install_record()
    shortcuts = [Path(p) for p in rec.get("shortcuts") or [] if isinstance(p, str) and _own_shortcut(p)]
    how, removal = how_installed()
    out(bold("\n  removing CHODE\n"))
    try:
        from . import fleet
        live = [(r, n) for home in fleet.FLEET_DIR.glob("*") if home.is_dir()
                for r in fleet.list_runs(home=home) for n in r.numbers() if r.state(n)["status"] in fleet.LIVE]
    except Exception:
        live = []
    done = []
    if live:
        out(f"  {len(live)} runner{'' if len(live) == 1 else 's'} still working: stopping {'it' if len(live) == 1 else 'them'} first")
        for r, n in live:
            r.stop(n)
        done.append(f"stopped {len(live)} runner(s)")
    for p in shortcuts:
        try:
            p.unlink()
            done.append(f"removed the shortcut {p}")
        except OSError as e:
            out(yellow(f"  could not remove {p}: {e.strerror or e}"))
    if rec.get("projects_dir"):
        out(dim(f"  your projects folder is yours and stays: {rec['projects_dir']}"))
    if CONFIG_DIR.is_dir():
        parts = sorted(((_size(p) if p.is_dir() else p.stat().st_size, p.name) for p in CONFIG_DIR.iterdir()), reverse=True)
        out(f"  {CONFIG_DIR} holds {_mb(sum(s for s, _ in parts))}: " + ", ".join(f"{n} ({_mb(s)})" for s, n in parts[:7]))
        out(dim("  that is your config (with any API keys you entered), your sessions, memory, backups and parked diffs"))
        wipe = False
        if keep_data:
            out(dim("  kept (--keep-data)"))
        elif interactive:
            wipe = ask(f"delete {CONFIG_DIR} too? This cannot be undone", False)
        elif yes and "--delete-data" in argv:
            wipe = True
        else:
            out(dim("  kept. To delete it as well: chode uninstall --yes --delete-data"))
        if wipe:
            what, left = _wipe_home(CONFIG_DIR)
            if not left:
                done.append(f"deleted {what}")
            else:
                still = [n for n in left if n in OWN_ENTRIES]
                done.append(f"deleted CHODE's files from {what}")
                if still:
                    out(yellow(f"  could not delete (in use?): {', '.join(still)}"))
                other = [n for n in left if n not in OWN_ENTRIES]
                if other:
                    out(dim(f"  left alone, because CHODE did not put them there: {', '.join(other[:8])}{' …' if len(other) > 8 else ''}"))
    for line in done:
        out(green("  ✓ " + line))
    if how == "checkout":
        out(f"\n  This CHODE runs from a folder, not an installed package. The last step is yours: delete the folder\n    {removal}\n")
    else:
        if how == "own":
            out(dim("\n  This CHODE lives in a private environment of its own (the installer made it because this system's"
                    "\n  Python is locked), so removing it means removing that folder."))
        out(f"\n  One step left, and it has to be you (a program can't delete itself while it runs). Paste this:\n\n    {cyan(removal)}\n")
    return done
