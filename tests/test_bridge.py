"""The Plan Bridge end to end, offline: a fake vendor CLI (tests/fake_cli.py) that starts CHODE's MCP server the
way a real host does. Covers the launch path from any directory, the prompt on stdin, the link back to this
session (permissions, checkpoints), hosted mode for `chode ride`, and config migration."""
import json
import os
import sys
from pathlib import Path

import pytest

from chode import plans, state
from chode.config import CONFIG_FILE, DEFAULT_CONFIG, load_config, save_config
from chode.llm import LLMClient
from chode.ui import SilentUI

FAKE = str(Path(__file__).with_name("fake_cli.py"))


@pytest.fixture
def fake_claude(project, monkeypatch, tmp_path_factory):
    """claude-plan wired to the fake CLI. Yields (cfg, app, read_log)."""
    tmp, cfg, app = project
    cfg["provider"] = "claude-plan"
    log = tmp_path_factory.mktemp("fakecli") / "log.json"
    monkeypatch.setenv("FAKE_CLI_LOG", str(log))
    monkeypatch.setattr(plans, "_which", lambda cmd: "/fake/" + cmd if cmd else None)
    monkeypatch.setattr(plans, "_argv0", lambda cmd: [sys.executable, FAKE] if cmd in ("claude", "/fake/claude") else None)
    return cfg, app, lambda: json.loads(log.read_text(encoding="utf-8"))


def test_tool_server_starts_from_any_directory():
    ok, n = plans.mcp_selftest()                       # runs from the temp dir, never from the repo
    assert ok and n >= 15, n
    spec = plans.chode_mcp_spec("edits", "/some/project")
    assert str(Path(plans.__file__).resolve().parent.parent) in spec["env"]["PYTHONPATH"].split(os.pathsep)
    assert spec["args"][-2:] == ["--mode", "edits"] and spec["env"]["CHODE_MCP_CWD"] == "/some/project"


def test_bridge_runs_tools_in_this_session(fake_claude, monkeypatch):
    cfg, app, read_log = fake_claude
    monkeypatch.setenv("FAKE_CLI_CALLS", json.dumps([
        {"name": "write_file", "arguments": {"path": "can.txt", "content": "thicc\n"}},
        {"name": "read_file", "arguments": {"path": "can.txt"}}]))
    out = LLMClient(cfg).chat("SYSTEM RULES", [{"role": "user", "content": 'say "hi"\n--and-a-flag-looking-line'}], tools=[{"name": "x"}])
    assert out["content"] == "did write_file, read_file"
    log = read_log()
    # the prompt went over stdin, the system prompt in a file: nothing user-written is on the command line
    assert log["prompt_source"] == "stdin" and log["prompt"] == 'say "hi"\n--and-a-flag-looking-line'
    assert log["system_file"] == "SYSTEM RULES" and not any("hi" in a for a in log["argv"])
    assert log["opt"]["--allowedTools"] == "mcp__chode" and log["opt"]["--tools"] == "" and log["servers"] == ["chode"]
    assert {"write_file", "bash", "remember", "skill", "set_todos"} <= set(log["tools"]) and "spawn_agent" not in log["tools"]
    assert [r["isError"] for r in log["results"]] == [False, False] and "thicc" in log["results"][1]["text"]
    # the write happened in THIS process: the file is there and /undo knows about it
    assert Path("can.txt").read_text(encoding="utf-8") == "thicc\n"
    assert "can.txt" in (app.checkpoints.undo() or "") and not Path("can.txt").exists()
    assert not list(Path(os.environ.get("TMPDIR", "/tmp")).glob("chode-sys-*"))      # temp files cleaned up


class AskingUI(SilentUI):
    interactive = True

    def __init__(self, answer):
        super().__init__()
        self.answer, self.asked = answer, []

    def ask_permission(self, req):
        self.asked.append(req["name"])
        return self.answer


@pytest.mark.parametrize("answer,created", [("n", False), ("y", True)])
def test_bridge_permission_prompt_is_this_sessions(fake_claude, monkeypatch, answer, created):
    cfg, app, read_log = fake_claude
    cfg["mode"] = "ask"
    app.ui = AskingUI(answer)
    app.perms = None
    monkeypatch.setenv("FAKE_CLI_CALLS", json.dumps([{"name": "write_file", "arguments": {"path": "p.txt", "content": "x"}}]))
    LLMClient(cfg).chat("s", [{"role": "user", "content": "go"}], tools=[{"name": "x"}])
    assert app.ui.asked == ["write_file"]              # asked HERE, with this session's UI — not on a tty by the child
    assert Path("p.txt").exists() is created
    assert read_log()["results"][0]["isError"] is (not created)


def test_tool_free_call_mounts_nothing(fake_claude):
    cfg, app, read_log = fake_claude
    assert LLMClient(cfg).chat("s", [{"role": "user", "content": "write a commit message"}], tools=None)["content"] == "pong"
    assert read_log()["servers"] == [] and read_log()["tools"] == []


def test_signed_out_cli_is_an_auth_error_not_an_answer(fake_claude, monkeypatch):
    from chode.llm import LLMError
    cfg, app, _ = fake_claude
    cfg["fallbacks"] = "off"
    monkeypatch.setenv("FAKE_CLI_AUTH", "out")
    monkeypatch.setattr(plans, "login", lambda *a, **k: (False, "nope"))
    with pytest.raises(LLMError) as ei:
        LLMClient(cfg).chat("s", [{"role": "user", "content": "hi"}], tools=None)
    assert ei.value.kind == "auth"


def test_legacy_template_with_prompt_on_argv_still_works_and_is_length_checked(fake_claude, monkeypatch):
    cfg, app, read_log = fake_claude
    cfg["plans"]["claude"]["command"] = "claude -p {prompt} --output-format json --mcp-config {mcp_config}"
    LLMClient(cfg).chat("s", [{"role": "user", "content": "short"}], tools=None)
    assert read_log()["prompt_source"] == "argv" and read_log()["prompt"].endswith("short")
    with pytest.raises(RuntimeError) as ei:
        plans.PlanClient(cfg, "claude-plan").chat("s", [{"role": "user", "content": "x" * 40000}], tools=False)
    assert "too long for a command line" in str(ei.value) and "stdin" in str(ei.value)


def test_hosted_mode_mounts_only_what_the_vendor_lacks(project):
    from chode.mcp import McpServer
    tmp, cfg, app = project

    def serve(host, mode):
        spec = plans.chode_mcp_spec(mode, tmp, host=host)
        s = McpServer("chode", {"transport": "stdio", **spec, "env": {**os.environ, **spec["env"]}})
        s.start()
        assert not s.error, s.error
        return s
    s = serve("claude", "edits")
    assert {t["name"] for t in s.tools} == set(plans.HOSTED_TOOLS)
    assert "Remembered" in s.call_tool("remember", {"text": "hosted memory works"})
    assert "unknown tool" in s.call_tool("bash", {"command": "echo hi"})          # not mounted: the vendor has its own shell
    s.stop()
    s = serve("codex", "edits")                        # codex doesn't ask before MCP calls → no unprompted push
    assert "ship" not in {t["name"] for t in s.tools}
    s.stop()
    s = serve("claude", "plan")
    assert "refused" in s.call_tool("ship", {})        # plan mode stays read-only even when hosted
    s.stop()


def test_hosted_image_tool_only_makes_new_images_inside_the_project(project, tmp_path_factory):
    """Gemini and Codex don't ask before an MCP call, so the one hosted tool that writes a file polices itself."""
    from chode.mcp import McpServer
    tmp, cfg, app = project
    outside = tmp_path_factory.mktemp("elsewhere") / "notes.svg"
    outside.write_text("the user's own file", encoding="utf-8")
    (tmp / "logo.svg").write_text("the user's logo", encoding="utf-8")
    (tmp / "main.py").write_text("print('hi')\n", encoding="utf-8")
    spec = plans.chode_mcp_spec("edits", tmp, host="gemini")
    here = {k: str(tmp) for k in ("TMPDIR", "TEMP", "TMP")}       # the temp folder counts as "inside"; pytest lives in it
    s = McpServer("chode", {"transport": "stdio", **spec, "env": {**os.environ, **spec["env"], **here}})
    s.start()
    assert not s.error, s.error
    try:
        assert "outside the project" in s.call_tool("generate_image", {"path": str(outside), "prompt": "x"})
        assert outside.read_text(encoding="utf-8") == "the user's own file"
        assert "already exists" in s.call_tool("generate_image", {"path": "logo.svg", "prompt": "x"})
        assert (tmp / "logo.svg").read_text(encoding="utf-8") == "the user's logo"
        assert "refused" in s.call_tool("generate_image", {"path": "main.py", "prompt": "x"})
        assert (tmp / "main.py").read_text(encoding="utf-8") == "print('hi')\n"
        assert "must end in" in s.call_tool("generate_image", {"path": "notes.txt", "prompt": "x"})
        assert not (tmp / "notes.txt").exists()                   # an "image" never lands on a non-image path
        assert "Generated" in s.call_tool("generate_image", {"path": "banner.svg", "prompt": "x", "title": "chode"})
        assert (tmp / "banner.svg").read_text(encoding="utf-8").lstrip().startswith("<svg")
    finally:
        s.stop()


def test_ride_reports_a_missing_cli_and_a_dead_tool_server(project, monkeypatch):
    tmp, cfg, app = project
    monkeypatch.setattr(plans, "_which", lambda cmd: None)
    msg = plans.ride("claude", cfg)
    assert "isn't installed" in msg and "npm i -g @anthropic-ai/claude-code" in msg and "NEW terminal" in msg
    assert "unknown ride target" in plans.ride("vim", cfg)
    monkeypatch.setattr(plans, "_argv0", lambda cmd: ["/bin/true"])
    monkeypatch.setattr(plans, "mcp_selftest", lambda spec=None, timeout=25: (False, "CHODE's tool server failed to start: boom"))
    assert "boom" in plans.ride("claude", cfg)


def test_ride_launches_the_tui_with_chode_mounted_and_cleans_up(project, monkeypatch):
    tmp, cfg, app = project
    seen = {}

    def fake_call(argv, **kw):
        seen["argv"] = argv
        seen["mcp"] = json.loads(open(argv[argv.index("--mcp-config") + 1], encoding="utf-8").read())
        seen["ctx"] = open(argv[argv.index("--append-system-prompt-file") + 1], encoding="utf-8").read()
        return 0
    monkeypatch.setattr(plans, "_argv0", lambda cmd: ["/fake/claude"])
    monkeypatch.setattr(plans.subprocess, "call", fake_call)
    assert plans.ride("claude", cfg, ["--resume", "abc"]) is None
    assert seen["argv"][0] == "/fake/claude" and seen["argv"][-2:] == ["--resume", "abc"]      # extra args reach the CLI in order
    server = seen["mcp"]["mcpServers"]["chode"]
    assert server["args"][3:5] == ["--host", "claude"] and "CHODE context" in seen["ctx"]
    assert not os.path.exists(seen["argv"][seen["argv"].index("--mcp-config") + 1])             # temp files removed afterwards


def test_codex_overrides_are_valid_toml():
    spec = {"command": r"C:\Users\rebec\venv\Scripts\python.exe", "args": ["-m", "chode", "mcp-serve"],
            "env": {"CHODE_MCP_CWD": r"C:\Users\rebec\My Project", "PYTHONPATH": r"C:\it's here"}}
    args = plans.codex_mcp_args(spec)
    assert args[0::2] == ["-c", "-c", "-c"]
    tomllib = pytest.importorskip("tomllib")
    doc = tomllib.loads("\n".join(a.replace("mcp_servers.chode.", "", 1) for a in args[1::2]))
    assert doc == spec                                 # backslashes, spaces and quotes survive


def test_saved_1x_templates_follow_the_new_defaults_and_saves_stay_small(project):
    tmp, cfg, app = project
    old_claude = ('claude -p {prompt} --output-format json --tools "" --strict-mcp-config --mcp-config {mcp_config} '
                  '--allowedTools mcp__chode__* {model} {resume}')
    CONFIG_FILE.write_text(json.dumps({"theme": "cyan", "plans": {
        "claude": {"command": old_claude, "model_flag": "--model {model}", "resume_flag": "--resume {id}"},
        "gemini": {"command": "gemini --my-own-flags {prompt}"}}}), encoding="utf-8")
    c = load_config(tmp)
    assert c["plans"]["claude"]["command"] == DEFAULT_CONFIG["plans"]["claude"]["command"]     # an old default is not a choice
    assert "{prompt}" not in c["plans"]["claude"]["command"]
    assert c["plans"]["gemini"]["command"] == "gemini --my-own-flags {prompt}"                  # a real customization is kept
    save_config(c)
    saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    assert saved == {"theme": "cyan", "plans": {"gemini": {"command": "gemini --my-own-flags {prompt}"}}}
    assert load_config(tmp)["bash_allow"] == DEFAULT_CONFIG["bash_allow"]                       # unsaved keys still load as defaults


def test_cli_forwards_ride_and_mcp_serve_arguments_verbatim():
    from chode.cli import _passthrough_at
    cases = {("ride", "claude", "--resume", "abc"): 0, ("--yolo", "ride", "codex"): 1, ("-p", "ride"): None,
             ("--mode", "edits", "mcp-serve", "--host", "claude"): 2, ("chat", "ride"): None, ("import", "--yes"): None, (): None}
    for raw, want in cases.items():
        assert _passthrough_at(list(raw)) == want, raw


def test_cli_errors_are_errors_not_answers(project):
    """A usage limit, a bad model, a signed-out CLI: none of these may come back as "the model's reply"."""
    tmp, cfg, app = project
    claude = plans.PlanClient(cfg, "claude-plan")
    with pytest.raises(RuntimeError) as ei:
        claude._parse(json.dumps({"type": "result", "is_error": True, "session_id": "s",
                                  "result": "There's an issue with the selected model (llama-3.3-70b). It may not exist."}), "")
    assert "selected model" in str(ei.value) and not isinstance(ei.value, plans.PlanAuthError)
    with pytest.raises(RuntimeError) as ei:
        claude._parse(json.dumps({"type": "result", "subtype": "error_max_turns", "result": ""}), "")
    assert "max turns" in str(ei.value)
    codex = plans.PlanClient(cfg, "codex-plan")
    lines = "\n".join(json.dumps(e) for e in [{"type": "thread.started", "thread_id": "t1"}, {"type": "turn.started"},
                                              {"type": "error", "message": "You've hit your usage limit. Try again at 3:15 PM."},
                                              {"type": "turn.failed", "error": {"message": "You've hit your usage limit."}}])
    with pytest.raises(RuntimeError) as ei:
        codex._parse(lines, "")
    assert "usage limit" in str(ei.value)
    gemini = plans.PlanClient(cfg, "gemini-plan")
    with pytest.raises(plans.PlanAuthError):
        gemini._parse(json.dumps({"session_id": "x", "error": {"type": "Error", "message": "Please set an Auth method in your settings.json", "code": 41}}), "")
    with pytest.raises(RuntimeError) as ei:
        gemini._parse(json.dumps({"session_id": "x", "error": {"type": "Error", "message": "Quota exceeded", "code": 429}}), "")
    assert "Quota exceeded" in str(ei.value)
    # and the lifeline reads them correctly
    from chode import lifeline
    assert lifeline.classify(None, "codex: You've hit your usage limit.") == "rate_limit"
    assert lifeline.classify(None, "Claude Code: There's an issue with the selected model (x). It may not exist.") == "not_found"


def test_render_command_never_resubstitutes_what_the_user_wrote():
    argv = plans.render_command("mycli --prompt={prompt} --model={model} --dir={cwd}", prompt="what does {cwd} mean? and {model}?",
                                model=["-m", "x"], cwd="/w")
    assert argv == ["mycli", "--prompt=what does {cwd} mean? and {model}?", "--model={model}", "--dir=/w"]


def test_current_cli_flags(project, monkeypatch):
    """codex has no --full-auto any more; gemini only learns about CHODE through a settings file."""
    tmp, cfg, app = project
    seen = {}

    def fake_run(argv, stdin_text, env, link, name, timeout=3600):
        seen["argv"], seen["env"], seen["input"] = argv, env, stdin_text
        if env and "GEMINI_CLI_SYSTEM_SETTINGS_PATH" in env:
            seen["settings"] = json.loads(open(env["GEMINI_CLI_SYSTEM_SETTINGS_PATH"], encoding="utf-8").read())
        out = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}) if "exec" in argv \
            else json.dumps({"response": "ok"})
        return plans._Done(0, out, "")
    monkeypatch.setattr(plans, "_which", lambda cmd: "/fake/" + cmd if cmd else None)
    monkeypatch.setattr(plans, "_argv0", lambda cmd: ["/fake/" + str(cmd).split("/")[-1]])
    monkeypatch.setattr(plans, "_run_cli", fake_run)
    for mode, want in (("ask", ["-s", "read-only"]), ("edits", ["-s", "workspace-write"]), ("plan", ["-s", "read-only"]),
                       ("yolo", ["--dangerously-bypass-approvals-and-sandbox"])):
        cfg["mode"] = mode
        assert plans.PlanClient(cfg, "codex-plan").chat("sys", [{"role": "user", "content": "hi"}])["content"] == "ok"
        a = seen["argv"]
        assert a[:2] == ["/fake/codex", "exec"] and "--full-auto" not in a and a[-1] == "-" and seen["input"].endswith("hi")
        assert all(w in a for w in want) and a.index("-c") > a.index("exec")       # overrides belong to `exec`
        assert any(x.startswith("mcp_servers.chode.env={") and " = " in x for x in a)
    cfg["mode"] = "ask"
    assert plans.PlanClient(cfg, "gemini-plan").chat("sys", [{"role": "user", "content": "hi"}])["content"] == "ok"
    a = seen["argv"]
    assert "--skip-trust" in a and a[a.index("--allowed-mcp-server-names") + 1] == "chode" and "--resume" not in a
    server = seen["settings"]["mcpServers"]["chode"]
    assert server["trust"] is True and server["args"][:3] == ["-m", "chode", "mcp-serve"]
    assert not os.path.exists(seen["env"]["GEMINI_CLI_SYSTEM_SETTINGS_PATH"])       # removed after the turn
    assert not (tmp / ".gemini").exists() and not (tmp / "AGENTS.md").exists()      # nothing written into the project


def test_ride_never_writes_private_memory_into_the_project(project, monkeypatch):
    from chode.paths import GLOBAL_MEMORY_FILE
    tmp, cfg, app = project
    GLOBAL_MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    GLOBAL_MEMORY_FILE.write_text("# private\nMy AWS account alias is acme-prod.\n", encoding="utf-8")
    (tmp / "AGENTS.md").write_text("# House rules\nTabs.\n", encoding="utf-8")
    monkeypatch.setattr(plans, "_argv0", lambda cmd: ["/fake/" + cmd])
    monkeypatch.setattr(plans.subprocess, "call", lambda argv, **kw: 0)
    for which in ("codex", "gemini"):
        assert plans.ride(which, cfg) is None
    assert (tmp / "AGENTS.md").read_text(encoding="utf-8") == "# House rules\nTabs.\n"
    assert not (tmp / "GEMINI.md").exists() and not (tmp / ".gemini").exists()
    GLOBAL_MEMORY_FILE.unlink()


def test_bridged_tools_run_on_the_turns_own_thread(fake_claude, monkeypatch):
    """Tool calls are queued by the socket threads and run by the thread that owns the turn — where prompts are
    read and where Ctrl-C lands — never on a socket thread."""
    import threading
    cfg, app, read_log = fake_claude
    ran_on = []
    from chode import agent
    real = agent._run_one_tool
    monkeypatch.setattr(agent, "_run_one_tool", lambda *a, **k: (ran_on.append(threading.current_thread().name), real(*a, **k))[1])
    monkeypatch.setenv("FAKE_CLI_CALLS", json.dumps([{"name": "list_dir", "arguments": {"path": "."}},
                                                     {"name": "list_dir", "arguments": {"path": "."}}]))
    LLMClient(cfg).chat("s", [{"role": "user", "content": "go"}], tools=[{"name": "x"}])
    assert ran_on == [threading.current_thread().name] * 2
    assert [r["isError"] for r in read_log()["results"]] == [False, False]


def test_interrupt_during_a_bridged_turn_stops_the_cli(fake_claude, monkeypatch):
    cfg, app, read_log = fake_claude
    cfg["mode"] = "ask"

    class Interrupting(AskingUI):
        def ask_permission(self, req):
            raise KeyboardInterrupt
    app.ui, app.perms = Interrupting("y"), None
    monkeypatch.setenv("FAKE_CLI_CALLS", json.dumps([{"name": "write_file", "arguments": {"path": "never.txt", "content": "x"}}]))
    with pytest.raises(KeyboardInterrupt):
        LLMClient(cfg).chat("s", [{"role": "user", "content": "go"}], tools=[{"name": "x"}])
    assert not Path("never.txt").exists()


def test_link_is_gone_after_the_turn(fake_claude, monkeypatch):
    """close() must really close: no listener left to connect to, no accept thread per message."""
    import socket
    import threading
    import time
    link = plans.BridgeLink()
    port = link.port
    socket.create_connection(("127.0.0.1", port), timeout=2).close()        # reachable while the turn runs
    link.close()
    time.sleep(0.6)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1)
    cfg, app, read_log = fake_claude
    before = threading.active_count()
    for _ in range(3):
        LLMClient(cfg).chat("s", [{"role": "user", "content": "go"}], tools=[{"name": "x"}])
    time.sleep(0.8)
    assert threading.active_count() <= before + 1, [th.name for th in threading.enumerate()]
