"""The landing page (site/index.html) keeps its promises: one self-contained file, small, readable without
JavaScript, and every figure it takes from the repo still true."""
import gzip
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HTML = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
TEXT = re.sub(r"\s+", " ", re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", HTML, flags=re.S))


def test_one_request_and_a_small_one():
    raw = HTML.encode("utf-8")
    assert len(raw) <= 120_000 and len(gzip.compress(raw)) <= 70_000     # most of it is the banner, carried inside the page
    # nothing is fetched: no src/href/url() to another host except plain links a person clicks
    fetched = re.sub(r'<link rel="canonical"[^>]*>', "", HTML)                   # a canonical link is a statement, not a request
    assert not re.search(r"""<(?:img|script|link|iframe|video|audio|source|object|embed)\b[^>]*(?:src|href)\s*=\s*["'](?:https?:)?//""", fetched)
    assert not re.search(r"url\(\s*['\"]?(?:https?:)?//", HTML) and "@import" not in HTML
    # pictures are part of the page itself (data: addresses), so showing them asks nobody for anything
    imgs = re.findall(r"<img\b[^>]*>", HTML)
    assert len(imgs) == 2 and all(re.search(r'\bsrc="data:image/webp;base64,[A-Za-z0-9+/=]{500,}"', t) and "alt=" in t for t in imgs)
    assert re.search(r'<link rel="icon" data-art="favicon" href="data:image/png;base64,[A-Za-z0-9+/=]{500,}">', HTML)
    scripts = re.findall(r"<script[^>]*>(.*?)</script>", HTML, flags=re.S)
    assert len(scripts) == 1 and len(scripts[0].encode("utf-8")) <= 4096
    for banned in ("google-analytics", "gtag(", "plausible", "posthog", "document.cookie", "localStorage", "fetch(", "XMLHttpRequest"):
        assert banned not in HTML


def test_it_reads_without_javascript_and_has_real_structure():
    assert len(re.findall(r"<h1[\s>]", HTML)) == 1 and len(re.findall(r"<main[\s>]", HTML)) == 1
    assert 'href="#main"' in HTML and 'id="main"' in HTML                      # skip link
    levels = [int(n) for n in re.findall(r"<h([1-6])[\s>]", HTML)]
    assert levels[0] == 1 and all(b - a <= 1 for a, b in zip(levels, levels[1:]))      # no skipped heading level
    assert len(re.findall(r"<details>", HTML)) == 6 and HTML.count("<table") == 2 and HTML.count("<caption>") == 2
    assert HTML.count('scope="col"') == 6 and HTML.count('scope="row"') == 11
    for must in ("irm https://raw.githubusercontent.com/chchchadzilla/chode/main/install.ps1 | iex",
                 "curl -fsSL https://raw.githubusercontent.com/chchchadzilla/chode/main/install.sh | sh",
                 "Nothing goes to us: there is no telemetry", "Keep can be undone", "parked for 14 days"):
        assert must in TEXT, must
    assert "prefers-color-scheme:light" in HTML and "prefers-reduced-motion" in HTML and ":focus-visible" in HTML
    assert 'aria-live="polite"' in HTML and "min-height:44px" in HTML


def test_figures_taken_from_the_repo_are_still_true():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"', pyproject, re.M).group(1)
    assert f">v{version}<" in HTML and f"New in {version}" in TEXT
    deps = re.search(r"^dependencies = \[(.*?)\]", pyproject, re.M | re.S).group(1)
    assert len(re.findall(r'"[^"]+"', deps)) == 1 and "One dependency." in TEXT
    assert re.search(r'requires-python = ">=3\.9"', pyproject) and "Python 3.9 or newer" in TEXT
    assert "MIT" in (ROOT / "LICENSE").read_text(encoding="utf-8")[:200] and "MIT licence" in TEXT
    from chode import fleet
    assert fleet.TRASH_DAYS == 14
    for cmd in ("race", "side", "runs", "privacy", "gui"):
        assert f"chode {cmd}" in TEXT
        from chode.cli import COMMANDS
        assert cmd in COMMANDS


def test_the_transcript_is_the_real_one_and_the_copy_stays_plain():
    for line in ("2 runners (claude-plan, claude-plan), each in its own copy of proj", "0:07 1 file +13 −0 check passed (0.0s)",
                 "0:10 1 file +20 −0 check passed (0.0s)", "keep which one? (passed the check: 1, 2)", "kept runner 2"):
        assert line in TEXT, line
    assert "A real run, 13 December 2026" in TEXT and "not a recording" in TEXT
    assert "—" not in HTML                                                    # no em dashes
    for hype in ("blazing", "seamless", "powerful", "revolutionary", "100x", "10x", "game-chang", "supercharge", "effortless"):
        assert hype not in TEXT.lower(), hype
    # the comparison is dated, sourced, and says where the other tool is better
    assert "Checked 13 December 2026 against Orca's source as it stood on 12 December 2026 and its v1.4.308 release" in TEXT and "Where Orca is the bigger tool" in TEXT
    assert len(re.findall(r'href="https://github\.com/stablyai/orca/[^"]+"', HTML)) == 7


def test_the_artwork_is_the_same_everywhere_and_ships_with_the_program():
    """The banner and the icon are two pictures in assets/. Everything else (the page's banner and tab icon, the
    Deck's icon, the icon on the Windows shortcut) is made from them by scripts/make_art.py."""
    import base64
    import io
    PIL = __import__("pytest").importorskip("PIL.Image")
    banner = re.search(r'<img class="banner" data-art="banner" width="(\d+)" height="(\d+)" alt="([^"]+)" src="data:image/webp;base64,([^"]+)"', HTML)
    assert banner and "v2.0.2" in banner.group(3) and "CHODE" in banner.group(3)
    shown = PIL.open(io.BytesIO(base64.b64decode(banner.group(4))))
    assert shown.size == (int(banner.group(1)), int(banner.group(2)))                    # the page reserves the right space
    source = PIL.open(ROOT / "assets" / "chodebanner.png")
    assert abs(shown.size[0] / shown.size[1] - source.size[0] / source.size[1]) < 0.01
    icon = PIL.open(ROOT / "assets" / "chodeicon.png")
    assert icon.size == (512, 512) and icon.mode == "RGBA" and icon.getpixel((0, 0))[3] == 0     # rounded: the corner is clear
    ico = PIL.open(ROOT / "chode" / "chode.ico")
    assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= set(ico.info.get("sizes") or ico.ico.sizes())
    assert 'chode = ["chode.ico"]' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")      # it is inside the wheel
    from chode import deck_page
    deck = re.findall(r"<img\b[^>]*>", deck_page.HTML)
    assert len(deck) == 1 and 'id="mk"' in deck[0] and 'src="data:image/webp;base64,' in deck[0] and "<svg class=\"mk\"" not in deck_page.HTML
    assert "drawImage(mk" in deck_page.HTML                                              # the tab icon is the same picture
