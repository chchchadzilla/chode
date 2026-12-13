"""Command-line entry point: `chode [command] [args] [flags]`."""
import argparse
import os
import shutil
import sys
from pathlib import Path

from . import VERSION, TAGLINE
from .config import MODES, PROVIDERS, load_config
from .paths import GLOBAL_SKILLS_DIR, PROJECT_DIRNAME, ensure_home
from .ui import bold, collision_intro, dim, red, set_theme, static_banner, yesno

COMMANDS = ("chat", "menu", "setup", "doctor", "health", "import", "migrate", "plans", "ride", "order", "backup",
            "index", "search", "banner", "ship", "release", "gui", "mcp-serve", "skills", "memory", "ledger",
            "conscience", "about", "version", "fix", "lifeline", "sampling", "tune", "why", "cans", "fleet-runner",
            "race", "side", "runs", "privacy", "uninstall", "sessions")

EPILOG = f"""commands:
  chat            talk to CHODE (default when piping or with -p)
  menu            the launcher (default on a terminal)
  setup           guided config: plan or key, model, mode, ORDER options
  import          one-click import of skills/rules/commands/MCP/hooks from every other coding agent
                  (add --drives to scan external/other drives, or give folders: chode import D:\\stuff ~/old-skills)
  sampling        view/edit temperature · top_p · top_k globally, per provider or per model (`chode sampling edit`)
  plans           detect Claude/Codex/Gemini CLIs and ride your subscription
  ride <cli>      open claude|codex|gemini with CHODE's tools + memory mounted
  race "<task>"   one task, several brains at once, each in its own private copy of the project; keep the best
                  (-n 3 · --with claude,codex,pollinations · --check "pytest -q" · --json)
  side "<task>"   the same for one runner, in the background, while you keep working
  runs            what is running or waiting for you: runs · runs board · runs diff 2 · runs keep 2 · runs drop all ·
                  runs tell 2 "<more>" · runs stop · runs undo · runs clean · runs trash
  order [fix]     audit this repo's ORDER; `fix` scaffolds + has the model write README/ABOUT/tests
  backup [list|restore N]   snapshot the project to ~/.chode/backups
  index · search <q>        build / query the local codebase index
  banner [name]   generate banner.svg/.png + icon.svg into ./assets
  ship [msg]      secret-scan, commit (model-written message), push
  release vX.Y.Z  bump, changelog, tag, push, GitHub release
  gui             the Deck — same brain, in your browser
  mcp-serve       run CHODE as an MCP server (what the Plan Bridge uses)
  fix             the connection doctor: finds a model that answers and fixes the config for you
  why             test the model connection; if it fails, the full walkthrough of what to do
  cans            your stack of tuna cans (ship = 1, release = a six-pack)
  sessions [words]   this project's saved sessions; with words, the ones that mention them (said, or done by a tool)
  privacy         every address CHODE can contact with your config, and what it keeps on this computer
  uninstall       remove CHODE: shortcuts, and (only if you say so) ~/.chode; prints the last command to paste
  lifeline        show what CHODE can fall back to on this machine (keys · local servers · free)
  skills [add|remove] · memory [export|clear] · ledger · conscience · doctor · health

{TAGLINE}."""


def run_skills_cli(cfg, argv):
    from .skills import discover_skills, install_skill
    if argv and argv[0] == "add":
        if len(argv) < 2:
            print(red("usage: chode skills add <dir|git-url> [name]"))
            return
        print(install_skill(argv[1], argv[2] if len(argv) > 2 else ""))
        return
    if argv and argv[0] == "remove":
        if len(argv) < 2:
            print(red("usage: chode skills remove <name>"))
            return
        s = discover_skills().get(argv[1])
        if not s:
            print(red(f"no skill named '{argv[1]}'"))
        elif GLOBAL_SKILLS_DIR.resolve() not in s.path.resolve().parents:
            print(red(f"'{argv[1]}' is a project skill — remove {s.path} yourself"))
        elif yesno(f"delete {s.path}?", False):
            shutil.rmtree(s.path)
            print(dim("removed"))
        return
    skills = discover_skills()
    if not skills:
        print(dim(f"  no skills installed. try: chode import · chode skills add <dir|git-url>\n"
                  f"  skill folders live in {GLOBAL_SKILLS_DIR} and ./{PROJECT_DIRNAME}/skills/"))
    for s in skills.values():
        print(f"  {bold(s.name)}  {dim(s.description[:90])}\n    {dim(str(s.path))}")


def run_memory_cli(cfg, argv):
    from .memory import MemoryStore
    import time
    store = MemoryStore(cfg)
    if argv and argv[0] == "export":
        out = Path(argv[1]) if len(argv) > 1 else Path("CHODE-memory.md")
        out.write_text(store.export_markdown(), encoding="utf-8")
        print(dim(f"exported → {out}"))
        return
    if argv and argv[0] == "clear":
        scope = argv[1] if len(argv) > 1 else "project"
        if yesno(f"clear {scope} memory?", False):
            store.clear(scope)
            print(dim("cleared"))
        return
    if argv and argv[0] == "add":
        e = store.add(" ".join(argv[1:]), source="user")
        print(dim(f"remembered {e['id']}") if e else red("nothing to add"))
        return
    entries = store.all()
    if not entries:
        print(dim("no memories yet"))
    for e in sorted(entries, key=lambda x: x.get("ts", 0))[-60:]:
        print(f"  {e['id']} {time.strftime('%m-%d', time.localtime(e.get('ts', 0)))} [{e.get('kind')}/{e.get('scope')}] {e['text'][:110]}")


PASSTHROUGH = ("ride", "mcp-serve")
_VALUE_FLAGS = ("-p", "--print", "--provider", "--model", "--mode", "--cwd", "--port")
FLEET_COMMANDS = ("race", "side", "runs")


def _passthrough_at(raw):
    """Index of a command whose arguments are forwarded verbatim, or None."""
    for i, tok in enumerate(raw):
        if tok in _VALUE_FLAGS:
            continue
        if i and raw[i - 1] in _VALUE_FLAGS:
            continue                      # the value of a flag (`chode -p ride` is a prompt, not the command)
        if tok.startswith("-"):
            continue
        return i if tok in PASSTHROUGH + FLEET_COMMANDS else None   # the first bare word is the command
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="chode", description=f"CHODE v{VERSION} — {TAGLINE}",
                                 epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", help="what to run (default: menu on a TTY, chat otherwise)")
    ap.add_argument("cmd_args", nargs="*", help="arguments for the command")
    ap.add_argument("-p", "--print", dest="oneshot", metavar="PROMPT", help="run one prompt non-interactively and exit")
    ap.add_argument("-c", "--continue", dest="cont", action="store_true", help="continue the most recent session in this directory")
    ap.add_argument("--provider", choices=list(PROVIDERS))
    ap.add_argument("--model")
    ap.add_argument("--mode", choices=list(MODES), help="permission mode for this run")
    ap.add_argument("--yolo", action="store_true", help="shortcut for --mode yolo")
    ap.add_argument("--no-mcp", action="store_true", help="don't start MCP servers")
    ap.add_argument("--no-intro", action="store_true", help="skip the intro animation")
    ap.add_argument("--cwd", help="run in this directory")
    ap.add_argument("--port", type=int, help="gui port")
    ap.add_argument("--version", action="version", version=f"CHODE {VERSION}")
    raw = list(sys.argv[1:] if argv is None else argv)
    cut = _passthrough_at(raw)
    if cut is not None:
        # `chode ride claude --resume abc`, `chode mcp-serve --host claude --mode edits`: everything after the
        # command belongs to it, in the order it was typed
        args = ap.parse_args(raw[:cut + 1])
        args.cmd_args = raw[cut + 1:]
    else:
        # sub-command flags (`chode import --drives`, `chode ship --no-push`, `chode index --full`, `chode order --json` …)
        # belong to the command, not to argparse: keep them, don't die on them
        args, unknown = ap.parse_known_args(raw)
        args.cmd_args = list(args.cmd_args) + list(unknown)

    if args.command == "mcp-serve":
        from .mcp_server import guard_stdout
        guard_stdout()                    # stdout is the JSON-RPC stream from here on; prints go to stderr
    if args.cwd:
        os.chdir(args.cwd)
    ensure_home()
    from .skills import ensure_builtin_skills
    ensure_builtin_skills()
    cfg = load_config()
    set_theme(cfg)
    if args.provider:
        cfg["provider"] = args.provider
        cfg["model"] = ""
    if args.model:
        from .config import normalize_model
        cfg["model"] = normalize_model(cfg["provider"], args.model)
    if args.yolo:
        cfg["mode"] = "yolo"
    elif args.mode:
        cfg["mode"] = args.mode
    if args.no_intro:
        cfg["intro"] = False

    cmd = args.command
    if cmd and cmd not in COMMANDS:
        # `chode "fix the tests"` → treat as a one-shot prompt
        args.oneshot = " ".join([cmd] + args.cmd_args)
        cmd = "chat"
    if not cmd:
        if args.oneshot or args.cont:
            cmd = "chat"
        elif sys.stdout.isatty() and sys.stdin.isatty() and not cfg.get("skip_menu"):
            cmd = "menu"
        else:
            cmd = "chat"

    if cmd == "mcp-serve":
        from .mcp_server import serve

        def flag(name, default=""):
            if name in args.cmd_args:
                i = args.cmd_args.index(name)
                if i + 1 < len(args.cmd_args):
                    return args.cmd_args[i + 1]
            return default
        serve(mode=flag("--mode", cfg["mode"]), host=flag("--host"), ask_on_tty="--ask-on-tty" in args.cmd_args)
        return

    if cmd == "fleet-runner":               # internal: one runner of a race or a side task (see fleet.py)
        from .fleet import runner_main
        if len(args.cmd_args) < 2:
            print(red("usage: chode fleet-runner <run folder> <n>   (started by `chode race` / `chode side`)"))
            sys.exit(2)
        sys.exit(runner_main(args.cmd_args[0], args.cmd_args[1]))

    if cmd in FLEET_COMMANDS:               # their own flags (-n, --with, --check, --mode …) arrive untouched
        from . import board, state
        from .ui import TerminalUI
        state.set_app(state.App(cfg, ui=TerminalUI()))
        rest = list(args.cmd_args)
        if cmd == "runs":
            board.cmd_runs(cfg, rest)
            return
        if rest and rest[0] in ("-h", "--help", "-?"):       # before anything looks for a brain
            print(board.usage(cmd))
            return
        if "--mode" not in rest and (args.mode or args.yolo):
            rest += ["--mode", cfg["mode"]]
        from . import lifeline
        lifeline.ensure_usable(cfg, notify=lambda m, lvl="warn": print(dim("  🪢 " + m)))
        run = board.cmd_race(cfg, rest, kind=cmd)
        sys.exit(0 if run else 1)

    if cmd == "chat":
        from .repl import start_chat
        oneshot = args.oneshot
        if oneshot and not sys.stdin.isatty():
            piped = sys.stdin.read().strip()
            if piped:
                oneshot += "\n\n[piped input]\n" + piped[:30000]
        if not oneshot:
            collision_intro(cfg)
        start_chat(cfg, args, cont=args.cont, oneshot=oneshot)
    elif cmd == "menu":
        from .menu import run_menu
        collision_intro(cfg)
        run_menu(cfg, args)
    elif cmd == "setup":
        from .wizard import run_wizard
        from .repl import start_chat
        static_banner()
        run_wizard(cfg)
        if sys.stdin.isatty() and yesno("start coding now?", True):
            start_chat(cfg, args)
    elif cmd == "doctor":
        from .doctor import run_doctor
        run_doctor(cfg)
    elif cmd == "health":
        from .doctor import run_health
        sys.exit(0 if run_health(cfg) else 1)
    elif cmd in ("import", "migrate"):
        from .wizard import run_import
        flags = [a for a in args.cmd_args if a.startswith("-")]
        paths = [a for a in args.cmd_args if not a.startswith("-")]
        drives = True if any(f in ("--drives", "--all-drives", "--external") for f in flags) else (False if "--no-drives" in flags else None)
        run_import(cfg, auto_yes="--yes" in flags or "-y" in flags, paths=paths, drives=drives)
    elif cmd in ("sampling", "tune"):
        from . import sampling
        from .llm import LLMClient
        out = sampling.handle(cfg, LLMClient(cfg), args.cmd_args)
        if out:
            print(out)
    elif cmd == "plans":
        from .wizard import run_plans
        run_plans(cfg)
    elif cmd == "ride":
        from .plans import ride
        if not args.cmd_args:
            print(red("usage: chode ride claude|codex|gemini [extra args for that cli]"))
            return
        out = ride(args.cmd_args[0], cfg, args.cmd_args[1:])
        if out:
            print(red("  ✗ " + str(out)))
            sys.exit(1)
    elif cmd == "order":
        from .wizard import run_order_cli
        run_order_cli(cfg, args.cmd_args)
    elif cmd == "backup":
        from .wizard import run_backup_cli
        run_backup_cli(cfg, args.cmd_args)
    elif cmd == "index":
        from .rag import Index
        from .ui import Spinner
        from .llm import LLMClient
        idx = Index(cfg=cfg)
        idx.load()
        embed = LLMClient(cfg).embed if cfg.get("rag", {}).get("embeddings") else None
        with Spinner("indexing"):
            stats = idx.build(embed=embed, full="--full" in args.cmd_args)
        print(f"  indexed {stats['files']} files · {stats['chunks']} chunks · {stats['secs']:.1f}s" + (" · embedded" if stats.get("embedded") else ""))
    elif cmd == "search":
        from .rag import Index, format_results
        idx = Index(cfg=cfg)
        if not idx.load() or not idx.chunks:
            idx.build()
        print(format_results(idx.search(" ".join(args.cmd_args), k=6)))
    elif cmd == "banner":
        from .banner import make_banner
        from .order import detect_project
        proj = detect_project()
        title = " ".join(args.cmd_args) or proj["name"]
        res = make_banner(cfg, title, proj["description"] or TAGLINE, Path("assets"), proj["description"])
        for k, v in res.items():
            print(f"  {k}: {v}")
    elif cmd == "ship":
        from .publish import ship
        from .llm import LLMClient
        from .agent import oneshot_ask
        from . import state
        from .ui import TerminalUI
        state.set_app(state.App(cfg, ui=TerminalUI()))
        client = LLMClient(cfg)
        msg = " ".join(a for a in args.cmd_args if not a.startswith("--")) or None
        print(ship(cfg=cfg, message=msg, push="--no-push" not in args.cmd_args, force="--force" in args.cmd_args,
                   ask_model=lambda p: oneshot_ask(client, p), confirm=lambda q, default=True: yesno(q, default)))
    elif cmd == "release":
        from .publish import release
        from .llm import LLMClient
        from .agent import oneshot_ask
        if not args.cmd_args:
            print(red("usage: chode release v1.2.3"))
            return
        client = LLMClient(cfg)
        print(release(cfg=cfg, version=args.cmd_args[0], ask_model=lambda p: oneshot_ask(client, p, max_tokens=1500),
                      draft="--draft" in args.cmd_args))
    elif cmd == "gui":
        from .gui import serve
        if args.port:
            cfg.setdefault("gui", {})["port"] = args.port
        serve(cfg)
    elif cmd == "skills":
        run_skills_cli(cfg, args.cmd_args)
    elif cmd == "memory":
        run_memory_cli(cfg, args.cmd_args)
    elif cmd == "ledger":
        from . import conscience
        n = int(args.cmd_args[0]) if args.cmd_args and args.cmd_args[0].isdigit() else 30
        for e in conscience.tail(n):
            print("  " + conscience.format_event(e))
    elif cmd == "conscience":
        from . import conscience
        print(conscience.load())
    elif cmd == "about":
        from .repl import start_chat
        from .commands import about_prompt_only
        from .order import detect_project
        start_chat(cfg, args, oneshot=about_prompt_only(detect_project()))
    elif cmd == "version":
        from . import MOTTO
        print(f"CHODE {VERSION} — {TAGLINE}\n{MOTTO} 🥫")
    elif cmd == "fix":
        from . import lifeline, state
        from .ui import TerminalUI
        ui = TerminalUI()
        state.set_app(state.App(cfg, ui=ui))
        print(bold("\n  🩹 CHODE connection doctor\n"))
        for p, ok_, note in lifeline.status(cfg):
            print(f"  {'✓' if ok_ else '·'} {p:<12} {dim(note)}")
        print()
        out = lifeline.run_fixer(cfg, ui=ui)
        print("\n  " + (out or "").strip().replace("\n", "\n  ") + "\n")
    elif cmd == "why":
        from . import lifeline
        from .llm import LLMClient
        from .ui import Spinner
        client = LLMClient(cfg)
        with Spinner("asking the model"):
            okp, err = client.probe()
        if okp:
            print(f"  ✓ nothing is wrong: {client.provider} / {client.model or '(default)'} answers.")
        else:
            print(f"  [{err.kind}] {' '.join(str(err).split())[:300]}\n")
            print("  " + lifeline.what_now(cfg, err, in_session=False).replace("\n", "\n  ") + "\n")
    elif cmd == "cans":
        from . import cans
        print(cans.shelf())
    elif cmd == "privacy":
        from .privacy import report
        print(report(cfg))
    elif cmd == "uninstall":
        from .privacy import uninstall
        uninstall(cfg, args.cmd_args)
    elif cmd == "sessions":
        import time
        from .session import search_sessions
        q = " ".join(a for a in args.cmd_args if not a.startswith("--"))
        found = search_sessions(q, limit=30)
        if "--json" in args.cmd_args:
            import json
            print(json.dumps(found))
        elif not found:
            print(dim(f"  no saved session here mentions \"{q}\"" if q else "  no saved sessions for this folder yet"))
        else:
            for s in found:
                print(f"  {time.strftime('%Y-%m-%d %H:%M', time.localtime(s['ts']))}  ({s['messages']} msgs)  {s['title'][:70]}"
                      + (dim(f"\n       …{s['snippet']}…") if s["snippet"] else ""))
            print(dim("\n  open one: chode, then /resume " + (q or "<words>")))
    elif cmd == "lifeline":
        from . import lifeline
        print(bold("\n  🪢 lifeline — what can answer on this machine\n"))
        for p, ok_, note in lifeline.status(cfg):
            print(f"  {'✓' if ok_ else '·'} {p:<12} {dim(note)}")
        lad = lifeline.ladder(cfg)
        print("\n  fallback order: " + (" → ".join(f"{p}{('/' + m) if m else ''}" for p, m in lad) if lad else "(fallbacks off)") + "\n")


if __name__ == "__main__":
    main()
