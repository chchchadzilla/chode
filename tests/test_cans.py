"""Tuna cans, the four-line failure block, and hints that name a command you can actually type."""
import json

from chode import cans, lifeline, ui
from chode.llm import LLMError


def test_score_reads_in_cans():
    assert [cans.for_score(s) for s in (0, 9, 10, 49, 50, 69, 70, 89, 90, 100)] == [0, 0, 1, 2, 3, 3, 4, 4, 5, 5]
    assert cans.bar(100) == cans.CAN * 5 and cans.bar(70) == cans.CAN * 4 + cans.GAP and cans.bar(0) == cans.GAP * 5


def test_stack_persists_and_shelf_draws(project, monkeypatch):
    monkeypatch.setattr(cans, "session", {"stacked": 0})
    if cans.CANS_FILE.exists():
        cans.CANS_FILE.unlink()
    assert "shelf is empty" in cans.shelf() and cans.total() == 0
    assert cans.line(1, "shipped thing") == f"{cans.CAN} +1 can — 1 on the shelf"
    assert cans.line(cans.SIX_PACK, "released v2.0.0") == f"{cans.CAN} a six-pack — 7 on the shelf"
    assert cans.total() == 7 and cans.session["stacked"] == 7 and json.loads(cans.CANS_FILE.read_text(encoding="utf-8"))["total"] == 7
    shelf = cans.shelf()
    assert "7 cans on the shelf" in shelf and cans.CAN * 7 in shelf and "released v2.0.0" in shelf
    cans.CANS_FILE.write_text("{not json", encoding="utf-8")          # a corrupt file must not break a ship
    assert cans.stack(1, "x") == 1


def test_ship_stacks_a_can_and_order_shows_cans(project, monkeypatch):
    from chode.order import status_line
    from chode.publish import ship
    tmp, cfg, app = project
    monkeypatch.setattr(cans, "session", {"stacked": 0})
    before = cans.total()
    (tmp / "a.txt").write_text("hello\n", encoding="utf-8")
    out = ship(cwd=tmp, cfg=cfg, message="feat: first can", push=False)
    assert "✓ committed" in out and cans.CAN in out and cans.total() == before + 1
    assert "nothing to commit" in ship(cwd=tmp, cfg=cfg, message="x", push=False) and cans.total() == before + 1   # no can for nothing
    line, audit = status_line(tmp, cfg)
    assert line.startswith("ORDER ") and cans.bar(audit["score"]) in line and f"{audit['score']}/100" in line


def test_failure_block_is_four_lines_and_specific(project):
    tmp, cfg, app = project
    cfg["provider"] = "anthropic"
    auth = lifeline.short_fix(cfg, LLMError("HTTP 401", kind="auth", provider="anthropic", model="claude-opus-5-5"), in_session=False)
    lines = auth.splitlines()
    assert len(lines) == 4 and "rejected your API key" in lines[0]
    assert "console.anthropic.com/settings/keys" in lines[1] and "pollinations" in lines[2] and "why" in lines[3]
    temp = lifeline.short_fix(cfg, LLMError('HTTP 400: "`temperature` is deprecated for this model."', kind="bad_request", status=400,
                                            provider="anthropic", model="claude-opus-5-5"))
    assert len(temp.splitlines()) == 4 and "Just try again" in temp and "/why" in temp
    # the free way out is never the thing that just failed
    poll = lifeline.short_fix(cfg, LLMError("429", kind="rate_limit", provider="pollinations", model="openai"))
    assert "pollinations" not in poll.splitlines()[2] and "ollama" in poll.splitlines()[2]
    for kind in ("network", "overloaded", "not_found", "unknown"):
        assert 3 <= len(lifeline.short_fix(cfg, LLMError("x", kind=kind, provider="groq", model="m")).splitlines()) <= 4


def test_hints_name_a_command_that_exists(monkeypatch, tmp_path):
    import shutil
    text = "run `chode setup` or chode fix · ~/.chode/config.json · chode-start · pip install chode · CHODE setup · chode -p \"hi\""
    monkeypatch.setattr(ui, "_RUNNER", None)
    monkeypatch.setattr(shutil, "which", lambda cmd, *a, **k: "/usr/bin/chode" if cmd == "chode" else None)
    assert ui.say(text) == text                                        # a real `chode` command: hints stay as written
    monkeypatch.setattr(ui, "_RUNNER", None)
    monkeypatch.setattr(shutil, "which", lambda cmd, *a, **k: None)
    monkeypatch.setenv("CHODE_LAUNCHER", str(tmp_path / "chode-launcher.py"))
    monkeypatch.chdir(tmp_path)
    start = ".\\chode-start" if ui.os.name == "nt" else "./chode-start"
    out = ui.say(text)
    assert f"`{start} setup`" in out and f"{start} fix" in out and f'{start} -p "hi"' in out
    assert "~/.chode/config.json" in out and "pip install chode" in out and "CHODE setup" in out and " chode-start " in out
    assert ui.dim("tip: chode import pulls your gear").endswith(f"{start} import pulls your gear")
    monkeypatch.setattr(ui, "_RUNNER", None)
    monkeypatch.delenv("CHODE_LAUNCHER")
    assert ui.say("chode doctor") == "python -m chode doctor"          # started with `python -m chode`
    monkeypatch.setattr(ui, "_RUNNER", None)
