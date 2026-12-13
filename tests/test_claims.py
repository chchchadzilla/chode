"""What CHODE says about itself, held to what the code does. A sentence in the README, the docs, the landing page
or the release notes that the code stops backing fails here."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

from chode import board, fleet, gui

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ["README.md", "CHANGELOG.md", ".github/release-body.md", "site/index.html"] + sorted(
    str(p.relative_to(ROOT)) for p in (ROOT / "docs").glob("*.md"))


def text(name):
    return (ROOT / name).read_text(encoding="utf-8")


def current_changelog():
    return text("CHANGELOG.md").split("## [2.0.0]")[0]


def test_sentences_the_code_does_not_back_are_gone():
    untrue = {
        "brain you didn't set up": "a race uses the brain you are on, which on a fresh install is the community model",
        "never denied on a timer": "a permission card counts as a no after 24 hours",
        "deleted on a rule or a timer": "parked work is deleted after 14 days",
        "Needs a git repository": "Orca opens plain folders too (docs/cli/reference.mdx)",
        "over 200 MB": "say the measured size and the version it was measured on",
    }
    for name in PUBLIC:
        body = current_changelog() if name == "CHANGELOG.md" else text(name)
        for phrase, why in untrue.items():
            assert phrase not in body, f"{name} still says “{phrase}” ({why})"


def test_numbers_in_the_docs_are_the_numbers_in_the_code():
    docs = text("docs/fleet.md")
    assert fleet.TRASH_DAYS == 14 and "14 days" in docs and "14 days" in text("README.md")
    assert fleet.PARK_MAX_MB == 200 and "200 MB" in docs
    assert (fleet.PLAIN_MAX_FILES, fleet.PLAIN_MAX_MB) == (20000, 500) and "20,000 files or 500 MB" in docs
    assert gui.WAIT_MAX == fleet.WAIT_MAX == 24 * 3600 and "a whole day" in text("docs/gui.md")
    for junk in ("node_modules/", "__pycache__/"):
        assert junk in fleet.JUNK and junk in docs
    for kept in ("build/", "dist/", "vendor/"):
        assert kept not in fleet.SHADOW_EXCLUDES and kept in docs       # a plain folder's runners get these
    assert ".env" in fleet.SHADOW_EXCLUDES and ".env" in fleet.COPY_IGNORED
    assert set(board.WORDS.values()) == {"Working", "Needs you", "Checking", "Done", "Failed", "Stopped", "Stale"}
    for word in ("Needs you", "Working", "Done", "Failed", "Stopped", "Stale"):
        assert f"| {word} |" in docs


def test_every_place_that_counts_the_tests_says_the_same_number():
    counts = {
        "README badge": re.search(r"tests-(\d+)%20passing", text("README.md")),
        "CHANGELOG": re.search(r"Verified here: (\d+) tests", current_changelog()),
        "release notes": re.search(r"(\d+) offline tests", text(".github/release-body.md")),
    }
    assert all(counts.values()), counts
    numbers = {k: int(m.group(1)) for k, m in counts.items()}
    assert len(set(numbers.values())) == 1, numbers
    # and it is the real number: what pytest itself collects from tests/
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", str(ROOT / "tests")], cwd=str(ROOT),
                         capture_output=True, text=True, timeout=300).stdout
    per_file = [int(m.group(1)) for m in re.finditer(r"^tests[\\/]\S+?\.py: (\d+)$", out, re.M)]
    total = re.search(r"(\d+) tests? collected", out)
    real = sum(per_file) if per_file else int(total.group(1)) if total else len(re.findall(r"^tests[\\/]\S+::", out, re.M))
    assert real > 200, out[-600:]
    assert set(numbers.values()) == {real}, f"the docs say {numbers}, pytest collects {real}"


def test_the_orca_comparison_is_dated_sourced_and_checkable():
    page = text("site/index.html")
    section = page[page.index("CHODE and Orca"):page.index("Where Orca is the bigger tool")]
    assert "13 December 2026" in section and "v1.4.308" in section and "207 MB" in section
    rows = re.findall(r"<tr><th scope=\"row\">(.*?)</th><td data-l=\"Orca\">(.*?)</td>", section, re.S)
    assert len(rows) == 6
    for title, cell in rows:
        assert "https://github.com/stablyai/orca/" in cell, f"the Orca cell for “{title}” has no source link"
    # each cited file exists in Orca's repository (checked when a checkout of it is next to this one)
    orca = ROOT.parent / "stablyai" / "orca"
    cited = re.findall(r"github\.com/stablyai/orca/blob/main/([^\"#]+)", section)
    assert len(cited) >= 5
    if not orca.is_dir():
        pytest.skip("no Orca checkout to check the cited files against")
    for path in cited:
        assert (orca / path).is_file(), f"cited Orca file is gone: {path}"
    ref = (orca / "docs/site/content/docs/cli/reference.mdx").read_text(encoding="utf-8")
    assert "as a folder workspace without Git worktrees or source control" in ref       # the sentence the page quotes
    recipe = (orca / "docs/site/content/docs/recipes/parallel-agents.mdx").read_text(encoding="utf-8")
    assert "killer move" in recipe


def test_a_race_on_the_community_model_says_so_before_it_starts(project):
    repo, cfg, app = project
    from test_fleet import seed
    seed(repo)
    run = fleet.new_run([{"task": "t", "provider": "pollinations", "model": "", "mode": "edits"},
                         {"task": "t", "provider": "local", "model": "m", "mode": "edits"}], cwd=repo)
    try:
        notes = "\n".join(board.start_notes(run, run.summaries(with_changes=False)))
        assert "pollinations" in notes and "public service" in notes and "chode fix" in notes
        quiet = fleet.new_run([{"task": "t", "provider": "local", "model": "m", "mode": "edits"}], cwd=repo)
        assert board.start_notes(quiet, quiet.summaries(with_changes=False)) == []
        quiet.drop_all()
    finally:
        run.drop_all()
    assert board.COMMUNITY == ("pollinations",) and "pollinations" not in [p for p, _m in board.usable_brains(
        dict(cfg, provider="local", fallbacks="auto"))][1:]
