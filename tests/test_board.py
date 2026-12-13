"""The parts of the fleet a person sees: who gets picked to run, the board, keep/drop/undo wording, `chode runs`,
session search, and the trust commands (`privacy`, `uninstall`)."""
import json
import os
import shutil
import time
from pathlib import Path

import pytest

from chode import board, fleet, privacy
from chode.config import save_config
from test_fleet import entry, git, seed, wait_for

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")


def finished_run(repo, n=2, kind="race"):
    """A run whose runners are marked done by hand (no model needed), each with one changed file."""
    run = fleet.new_run([{"task": "tidy up", "provider": "local", "model": "m1", "mode": "edits"}] * n, kind=kind, cwd=repo, label="tidy up")
    for i in run.numbers():
        (run.worktree(i) / f"made{i}.txt").write_text(f"by runner {i}\n", encoding="utf-8")
        fleet._write_json(run.dir / str(i) / "state.json", {"status": "done", "started": time.time() - 65, "ended": time.time() - 5,
                                                              "heartbeat": time.time(), "final": f"Made made{i}.txt.\nSecond line.",
                                                              "provider": "local", "model": "m1"})
    return run


def test_a_race_only_uses_brains_you_set_up(project, monkeypatch):
    repo, cfg, app = project
    cfg.update(provider="anthropic", model="claude-opus-5-5", mode="ask")
    cfg["api_keys"] = {"anthropic": "sk-x"}
    one = board.pick_entries(cfg, "do it")                           # fallbacks are off in tests → the brain in use only
    assert [(e["provider"], e["model"]) for e in one] == [("anthropic", "claude-opus-5-5")] * 2
    assert one[0]["hint"] != one[1]["hint"] and all(e["hint"] for e in one)          # same brain twice → two approaches
    assert all(e["mode"] == "edits" for e in one)                    # `ask` → a runner edits its own copy, commands still ask
    cfg["fallbacks"] = "auto"
    cfg["api_keys"]["groq"] = "gsk_x"
    monkeypatch.setattr("chode.lifeline.usable", lambda c, p: p in ("anthropic", "groq"))
    picked = [e["provider"] for e in board.pick_entries(cfg, "do it")]
    assert picked == ["anthropic", "groq"] and "pollinations" not in picked          # never the community model, unasked
    assert all(not e["hint"] for e in board.pick_entries(cfg, "do it"))
    named = board.pick_entries(cfg, "do it", with_="claude,codex, pollinations:openai")
    assert [(e["provider"], e["model"]) for e in named] == [("claude-plan", ""), ("codex-plan", ""), ("pollinations", "openai")]
    assert len(board.pick_entries(cfg, "x", n=4, with_="groq")) == 4
    with pytest.raises(fleet.FleetError, match="isn't a brain"):
        board.pick_entries(cfg, "x", with_="gpt9000")
    with pytest.raises(fleet.FleetError, match="more than the limit"):
        board.pick_entries(cfg, "x", n=9)
    cfg["mode"] = "plan"
    with pytest.raises(fleet.FleetError, match="read-only"):
        board.pick_entries(cfg, "x")
    assert board.pick_entries(cfg, "x", mode="yolo")[0]["mode"] == "yolo"
    with pytest.raises(fleet.FleetError, match="what should they do"):
        board.start(cfg, "   ")


def test_options_come_first_and_the_task_is_never_misread():
    assert board.split_task('-n 2 --with claude,codex --check "pytest -q" add a toggle, don\'t break it') == (
        "add a toggle, don't break it", {"n": "2", "with": "claude,codex", "check": "pytest -q"})
    assert board.split_task("fix the --json flag and the --mode handling in cli.py") == ("fix the --json flag and the --mode handling in cli.py", {})
    assert board.split_task("--with=pollinations make it faster") == ("make it faster", {"with": "pollinations"})
    assert board._flags(["add a toggle", "-n", "2", "--with", "claude", "--json", "--check", "npm test"]) == (
        ["add a toggle"], {"n": "2", "with": "claude", "json": True, "check": "npm test"})


def test_the_board_says_the_same_six_words_everywhere(project):
    repo, cfg, app = project
    seed(repo)
    run = finished_run(repo, 3)
    fleet._write_json(run.dir / "2" / "state.json", {"status": "waiting", "started": time.time() - 30, "heartbeat": time.time(),
                                                      "waiting": {"id": "abc123", "kind": "permission", "summary": "bash $ npm test"}})
    fleet._write_json(run.dir / "3" / "state.json", {"status": "working", "started": time.time() - 500, "heartbeat": time.time() - 400, "pid": 0})
    text = "\n".join(board.table(run, width=160))
    assert "Done" in text and "Needs you" in text and "wants: bash $ npm test" in text and "Stale" in text and "1 file +1 −0" in text
    assert all(len(ln) <= 160 for ln in board.table(run, width=160))                 # nothing wraps
    assert set(board.WORDS.values()) == {"Working", "Needs you", "Checking", "Done", "Failed", "Stopped", "Stale"}
    assert board.attention(repo) == (1, 0, 2)                        # needs you · working · finished (Stale counts as finished)
    ov = board.overview(repo)
    assert ov[0]["id"] == run.id and [r["word"] for r in ov[0]["runners"]] == ["Done", "Needs you", "Stale"] and ov[0]["disk"] > 0
    assert json.loads(json.dumps(ov))                                # `chode runs --json` can print it
    said = board.results(run)
    assert any("Made made1.txt." in ln for ln in said)
    run.drop_all()


def test_keep_drop_and_undo_tell_you_what_happened(project, capsys):
    repo, cfg, app = project
    seed(repo)
    run = finished_run(repo, 2)
    assert "no runner 7" in "\n".join(board.keep(run, 7))
    lines = "\n".join(board.keep(run, 2))
    assert "kept runner 2" in lines and "made2.txt" in lines and "undo: /runs undo" in lines and "parked for 14 days" in lines
    assert (repo / "made2.txt").exists() and not (repo / "made1.txt").exists()
    assert all(run.worktree(i) is None for i in run.numbers())      # the race is over: every copy is cleared …
    assert len(list((run.dir.parent / "trash").glob("*.patch"))) == 2   # … and both diffs are parked
    board.cmd_runs(cfg, [], cwd=repo)
    out = capsys.readouterr().out
    assert "runner 2 was kept" in out and "copy cleared" in out
    assert "put back 1 file" in "\n".join(board.undo(run)) and not (repo / "made2.txt").exists()
    assert "nothing to undo" in "\n".join(board.undo(run))
    # a conflict: the user edits the same line the runner did
    run = finished_run(repo, 1)
    (run.worktree(1) / "app.py").write_text("one\ntwo\nthree\nfour\nFIVE runner\n", encoding="utf-8")
    (repo / "app.py").write_text("one\ntwo\nthree\nfour\nfive USER\n", encoding="utf-8")
    lines = "\n".join(board.keep(run, 1))
    assert "nothing was changed" in lines and "app.py" in lines and not (repo / "made1.txt").exists() and run.worktree(1)
    assert "dropped runner 1" in "\n".join(board.drop(run, "1")) and "nothing left to drop" in "\n".join(board.drop(run))
    board.cmd_runs(cfg, ["trash"], cwd=repo)
    assert "git apply" in capsys.readouterr().out


def test_runs_clean_lists_first_and_never_touches_a_working_runner(project, capsys):
    repo, cfg, app = project
    seed(repo)
    run = finished_run(repo, 2, kind="side")
    fleet._write_json(run.dir / "2" / "state.json", {"status": "working", "started": time.time(), "heartbeat": time.time()})
    board.cmd_runs(cfg, ["clean", "--yes"], cwd=repo)
    out = capsys.readouterr().out
    assert "runner 1: Done" in out and "removed 1 copy" in out
    assert run.worktree(1) is None and run.worktree(2) is not None
    board.cmd_runs(cfg, ["--json"], cwd=repo)
    data = json.loads(capsys.readouterr().out)
    assert data[0]["kind"] == "side" and [r["gone"] for r in data[0]["runners"]] == [True, False]
    board.cmd_runs(cfg, ["nonsense"], cwd=repo)
    assert "Try:" in capsys.readouterr().out
    fleet._write_json(run.dir / "2" / "state.json", {"status": "done", "started": 1, "ended": 2, "heartbeat": 2})
    run.drop_all()


def test_with_nobody_watching_a_runner_is_told_no_not_left_waiting(project, mock_llm, capsys):
    from mock_server import per_conversation
    repo, cfg, app = project
    seed(repo)
    script = per_conversation([{"content": "", "tool_calls": [{"name": "bash", "arguments": {"command": "echo hi > out.txt"}}]}, "It was denied, so I stopped."])
    with mock_llm(script=script) as m:
        run = fleet.new_run([entry(m.url, task="run it", mode="ask")], cwd=repo)
        run.start_all()
        assert board.watch(run, cfg, interactive=False) == "finished"
    assert run.state(1)["status"] == "done" and not (run.worktree(1) / "out.txt").exists()
    assert "denied (nobody is watching" in capsys.readouterr().err
    run.drop_all()


def test_a_check_runs_in_every_copy_and_is_part_of_the_run(project, mock_llm):
    from mock_server import per_conversation
    repo, cfg, app = project
    seed(repo)
    script = per_conversation([{"content": "", "tool_calls": [{"name": "write_file", "arguments": {"path": "ok.txt", "content": "ok\n"}}]}, "Done."])
    with mock_llm(script=script) as m:
        cfg.update(provider="local", model="mock-1", mode="yolo")
        cfg["base_urls"] = {"local": m.url}
        save_config(cfg)                                              # runners read the config from disk
        run = board.start(cfg, "make ok.txt", n=2, check='python3 -c "import os,sys; sys.exit(0 if os.path.exists(\'ok.txt\') else 3)"')
        assert fleet.Run(run.dir).meta["check"].startswith("python3 -c")          # any window that watches runs the same check
        assert board.watch(run, cfg, interactive=False) == "finished"
    rows = board.rows_of(run)
    assert [r["check"]["code"] for r in rows] == [0, 0] and "check passed" in "\n".join(board.table(run, rows, width=160))
    (run.worktree(1) / "ok.txt").unlink()
    assert board.run_check(run, 1, run.meta["check"])["code"] == 3
    run.drop_all()


def test_sessions_are_found_by_what_was_said_and_by_what_the_tools_did(project):
    from chode.session import SessionStore, search_sessions
    repo, cfg, app = project
    a = SessionStore()
    a.save([{"role": "user", "content": "fix the login page"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "name": "edit_file", "arguments": {"path": "src/auth/session.py", "old_str": "a", "new_str": "b"}}]},
            {"role": "tool", "tool_call_id": "1", "name": "edit_file", "content": "Edited src/auth/session.py"},
            {"role": "assistant", "content": "The cookie now expires correctly."}], model="m")
    time.sleep(0.02)
    b = SessionStore()
    b.file = b.file.with_name("later.json")
    b.save([{"role": "user", "content": "write a haiku about tuna"}, {"role": "assistant", "content": "Silver in the can"}])
    assert [s["title"] for s in search_sessions("")] == ["write a haiku about tuna", "fix the login page"]
    assert [s["title"] for s in search_sessions("cookie expires")] == ["fix the login page"]
    hit = search_sessions("auth/session.py")                         # a file a tool touched, never typed by the user
    assert len(hit) == 1 and "session.py" in hit[0]["snippet"] and hit[0]["messages"] == 4
    assert search_sessions("TUNA haiku")[0]["file"] == "later.json" and search_sessions("no such words here") == []


def test_privacy_is_worked_out_from_the_config_not_written_by_hand(project, monkeypatch):
    repo, cfg, app = project
    cfg.update(provider="anthropic", fallbacks="auto")
    cfg["api_keys"] = {"anthropic": "sk-ant-x", "groq": "gsk-x"}
    cfg["mcp_servers"] = {"docs": {"url": "https://mcp.example.dev/sse"}, "fs": {"command": "npx", "args": ["-y", "fs-server"]}}
    monkeypatch.setattr("chode.lifeline.usable", lambda c, p: p in ("anthropic", "groq", "pollinations"))
    d = privacy.destinations(cfg)
    assert d["brain"] == ("anthropic", "https://api.anthropic.com")
    assert [p for p, _ in d["fallbacks"]] == ["groq", "pollinations"] and "community" in d["fallbacks"][1][1]
    assert dict(d["mcp"])["docs"] == "https://mcp.example.dev/sse" and "runs `npx" in dict(d["mcp"])["fs"] and d["images"] == []
    text = privacy.report(cfg)
    assert "No telemetry" in text and "api.groq.com" in text and "blanked first" in text
    cfg.update(provider="ollama", fallbacks=False, redact_secrets=False)
    text = privacy.report(cfg)
    assert "nothing leaves it" in text and "fallbacks are off" in text and "redaction is OFF" in text and "api.groq.com" not in text
    cfg["provider"] = "claude-plan"
    assert "`claude` program on this computer" in privacy.report(cfg)
    # "this computer" is decided by the ADDRESS, never by the provider's name
    for url, local in (("http://localhost:11434/v1", True), ("http://127.0.0.1:1234/v1", True), ("http://127.8.9.1/v1", True),
                       ("http://[::1]:8080/v1", True), ("http://192.168.1.50:11434/v1", False), ("https://ollama.example.com/v1", False),
                       ("http://10.0.0.7:8000/v1", False), ("http://localhost.evil.example/v1", False)):
        assert privacy.on_this_computer(url) is local, url
    cfg.update(provider="ollama")
    cfg["base_urls"] = {"ollama": "http://192.168.1.50:11434/v1", "local": "https://llm.example.com/v1"}
    text = privacy.report(cfg)
    brain = next(ln for ln in text.splitlines() if "192.168.1.50" in ln)
    assert "NOT this computer" in brain and "on your network" in brain and "nothing leaves it" not in brain
    only_here = text.split("looked for on this computer only")[1].split("\n")[1]
    assert "192.168.1.50" not in only_here and "llm.example.com" not in only_here and "localhost:1234" in only_here
    assert "llm.example.com" in text.split("your config points there")[1].split("\n")[1]
    assert "never switches brains" in text and "never a brain you didn't set up" not in text


# Pages CHODE only ever *shows* or opens in your browser when you ask for help (where to get a key, a model list…).
HELP_LINKS = {"ai.google.dev", "aistudio.google.com", "api-docs.deepseek.com", "api.together.ai", "cloud.cerebras.ai",
              "console.anthropic.com", "console.groq.com", "console.mistral.ai", "console.x.ai", "docs.anthropic.com",
              "docs.mistral.ai", "docs.perplexity.ai", "docs.together.ai", "docs.x.ai", "github.com", "huggingface.co",
              "inference-docs.cerebras.ai", "keepachangelog.com", "learn.microsoft.com", "lmstudio.ai", "nodejs.org",
              "ollama.com", "openrouter.ai", "platform.deepseek.com", "platform.moonshot.ai", "platform.openai.com",
              "portal.azure.com", "resource.openai.azure.com", "semver.org", "www.perplexity.ai", "www.w3.org"}


def test_every_address_in_the_source_is_a_brain_an_image_api_github_or_a_help_link():
    """`chode privacy` says CHODE has no telemetry and names what it can contact. This is that claim, enforced:
    a new host anywhere in the package fails here until it is put in the right list (and in privacy.py)."""
    import re
    from urllib.parse import urlparse
    from chode.config import PROVIDERS
    contacted = {urlparse(v[1]).hostname for v in PROVIDERS.values() if v[1]} | set(privacy.IMAGE_APIS.values()) | {
        "api.github.com", "localhost", "127.0.0.1"}
    found = set()
    for f in Path(privacy.__file__).parent.glob("*.py"):
        found |= {m.group(1).lower().rstrip(".") for m in re.finditer(r"https?://([A-Za-z0-9.\-]+)", f.read_text(encoding="utf-8"))}
    unknown = found - contacted - HELP_LINKS
    assert not unknown, f"new address(es) in the source: {sorted(unknown)}"
    assert not (contacted & HELP_LINKS - {"openrouter.ai"})


def test_uninstall_removes_what_the_installer_made_and_asks_before_your_data(project, monkeypatch, tmp_path):
    repo, cfg, app = project
    home = tmp_path / "chodehome"
    home.mkdir()
    monkeypatch.setattr(privacy, "CONFIG_DIR", home)
    link, other, another = tmp_path / "CHODE.lnk", tmp_path / "important.docx", tmp_path / "Taxes 2026.lnk"
    link.write_text("x", encoding="utf-8")
    other.write_text("not ours", encoding="utf-8")
    another.write_text("a shortcut, but not CHODE's", encoding="utf-8")
    (home / "config.json").write_text("{}", encoding="utf-8")
    (home / "installed.json").write_text(json.dumps({"shortcuts": [str(link), str(other), str(another), 5], "projects_dir": str(tmp_path / "Documents")}), encoding="utf-8")
    said = []
    done = privacy.uninstall(cfg, ["--yes"], out=said.append)
    assert not link.exists() and other.exists() and another.exists()   # only CHODE's own shortcut, never whatever the list names
    assert home.exists() and any("removed the shortcut" in d for d in done) and any("stays" in s for s in said)
    assert any("pip uninstall" in s or "delete the folder" in s for s in said)
    done = privacy.uninstall(cfg, ["--yes", "--delete-data"], out=said.append)
    assert not home.exists() and any("deleted" in d for d in done)


def test_uninstall_deletes_only_chodes_own_files_wherever_its_home_is(project, monkeypatch, tmp_path):
    repo, cfg, app = project
    # CHODE_HOME pointed at a folder that holds other things too (a synced folder, say)
    shared = tmp_path / "Dropbox"
    (shared / "sessions").mkdir(parents=True)
    (shared / "sessions" / "a.json").write_text("{}", encoding="utf-8")
    (shared / "config.json").write_text("{}", encoding="utf-8")
    (shared / "config.json.broken-1").write_text("{", encoding="utf-8")
    (shared / "Family photos").mkdir()
    (shared / "Family photos" / "one.jpg").write_bytes(b"jpg")
    (shared / "thesis.docx").write_text("mine", encoding="utf-8")
    monkeypatch.setattr(privacy, "CONFIG_DIR", shared)
    said = []
    done = privacy.uninstall(cfg, ["--yes", "--delete-data"], out=said.append)
    assert sorted(p.name for p in shared.iterdir()) == ["Family photos", "thesis.docx"]
    assert (shared / "Family photos" / "one.jpg").read_bytes() == b"jpg"
    assert any("deleted CHODE's files" in d for d in done) and any("left alone" in s and "thesis.docx" in s for s in said)
    # ~/.chode is a link to a folder on another disk: the files go, the link goes, and it says so truthfully
    real, link = tmp_path / "bigdisk" / "chode-data", tmp_path / "dot-chode"
    (real / "memory").mkdir(parents=True)
    (real / "config.json").write_text("{}", encoding="utf-8")
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        return                                                       # Windows without the right to make links
    monkeypatch.setattr(privacy, "CONFIG_DIR", link)
    done = privacy.uninstall(cfg, ["--yes", "--delete-data"], out=said.append)
    assert not real.exists() and not link.is_symlink()
    assert any("deleted" in d and "chode-data" in d and "most of" not in d for d in done)


def test_the_removal_command_matches_how_chode_was_installed(monkeypatch, tmp_path):
    import sys
    from importlib import metadata

    class Dist:
        def locate_file(self, name):
            return Path(privacy.__file__).resolve().parent
    monkeypatch.setattr(metadata, "distribution", lambda name: Dist())
    # 1. the private environment install.sh makes on a system whose Python is locked
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    venv = tmp_path / "share" / "chode" / "venv"
    venv.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(venv))
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    kind, cmd = privacy.how_installed()
    if os.name != "nt":
        assert kind == "own" and cmd.startswith("rm -rf") and str(venv.parent) in cmd and "pip uninstall" not in cmd
    # 2. somebody's own virtual environment: that environment's Python, not whatever `python3` happens to be
    other = tmp_path / "proj" / ".venv"
    other.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(other))
    monkeypatch.setattr(sys, "executable", str(other / "bin" / "python"))
    monkeypatch.setattr(privacy.shutil, "which", lambda name: "/usr/bin/" + name)
    kind, cmd = privacy.how_installed()
    assert kind == "venv" and str(other / "bin" / "python") in cmd and cmd.endswith("-m pip uninstall -y chode")
    # 3. a plain install: the short name, when the short name really is this Python
    monkeypatch.setattr(sys, "prefix", "/usr")
    monkeypatch.setattr(sys, "executable", "/usr/bin/python3")
    assert privacy.how_installed() == ("pip", "python3 -m pip uninstall -y chode")
    # a real environment, where bin/python is a LINK to the system's Python: the short name must not be offered
    import subprocess
    env = tmp_path / "realenv"
    made = subprocess.run([sys.orig_argv[0] if hasattr(sys, "orig_argv") else "python3", "-m", "venv", "--without-pip", str(env)], capture_output=True)
    exe = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if made.returncode == 0 and exe.exists():
        monkeypatch.setattr(privacy.shutil, "which", lambda name: os.path.realpath(exe))     # what `python` finds: the system's
        monkeypatch.setattr(sys, "prefix", str(env))
        monkeypatch.setattr(sys, "executable", str(exe))
        kind, cmd = privacy.how_installed()
        assert kind == "venv" and str(exe) in cmd, cmd
    # 4. not a package at all
    monkeypatch.setattr(metadata, "distribution", lambda name: (_ for _ in ()).throw(metadata.PackageNotFoundError(name)))
    assert privacy.how_installed()[0] == "checkout"


def test_help_or_a_mistyped_option_never_starts_runners(project, monkeypatch, capsys):
    """`chode race --help` used to start a race whose task was "--help": the project went to a model and the
    quota was spent on a task nobody meant."""
    from chode import cli
    from chode.config import load_config
    started = []
    monkeypatch.setattr(board, "start", lambda cfg, task, **kw: started.append(task) or (_ for _ in ()).throw(board.FleetError("stop here")))
    cfg = load_config()
    for kind in ("race", "side"):
        for flag in ("--help", "-h"):
            cli.main([kind, flag])
            assert f"chode {kind}" in capsys.readouterr().out
        for argv in (["--chekc", "pytest -q", "fix it"], ["--with"], ["-n"], ["--json=1", "fix"]):
            assert board.cmd_race(cfg, argv, kind=kind) is None
            out = capsys.readouterr().out
            assert "is not an option" in out and "Nothing was started" in out
    cli.main(["runs", "--help"])
    assert "chode runs keep <n>" in capsys.readouterr().out
    assert started == []
    # typed in a session
    from chode.commands import handle_slash
    from chode.repl import Repl
    repl = Repl(cfg, None)
    handle_slash("/race --help", repl)
    assert "/race [-n N]" in capsys.readouterr().out
    handle_slash("/side -n 2 --bogus fix it", repl)
    assert "--bogus is not an option of side" in capsys.readouterr().out
    assert started == []
    assert board.not_a_task("--help", "race")[0] is True
    assert board.not_a_task("--verbose", "race")[0] is False
    # what is a task stays a task: a quoted task that opens with a dash, a number, plain words
    for first in ("--help flag is broken, fix it", "-1 should not crash the parser", "fix", "don't", ""):
        assert board.not_a_task(first, "race") is None
    assert board.cmd_race(cfg, ["--help flag is broken, fix it"]) is None      # reached start(), which this test stops
    assert started == ["--help flag is broken, fix it"]
