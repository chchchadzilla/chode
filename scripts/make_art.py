#!/usr/bin/env python3
"""CHODE's own artwork, derived from two pictures kept in assets/:

    assets/chodebanner.png   the banner (mascot, wordmark, what is new)
    assets/chodeicon.png     the icon, cut out of the banner

From them this writes:

    chode/chode.ico          the icon Windows shows on the CHODE shortcut (ships inside the package)
    assets/chodesocial.png   1280 x 640, for the repository's social preview
    site/index.html          the banner, the tab icon and the icon next to the name, embedded in the page
    chode/deck_page.py       the icon next to the name in the Deck, embedded in the page

Both pages stay one file that loads nothing: the pictures go in as data: addresses. Run it again after changing
either picture:  python scripts/make_art.py     (needs Pillow)
"""
import base64
import io
import re
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
BANNER, ICON = ROOT / "assets" / "chodebanner.png", ROOT / "assets" / "chodeicon.png"
SITE_BANNER_WIDTH = 1400            # the page shows it at most 920 px wide; this keeps it sharp on a dense screen


def data_uri(im, fmt, **opts):
    buf = io.BytesIO()
    im.save(buf, fmt, **opts)
    return f"data:image/{fmt.lower()};base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def on_black(im):
    out = Image.new("RGB", im.size, (0, 0, 0))
    out.paste(im, mask=im.getchannel("A") if im.mode == "RGBA" else None)
    return out


def embed(path, art, uri):
    """Put `uri` into the tag marked data-art="<art>" in `path`. Returns True when the file changed."""
    text = path.read_text(encoding="utf-8")
    new, n = re.subn(r'(data-art="%s"[^>]*?\b(?:src|href)=")[^"]*(")' % re.escape(art), lambda m: m.group(1) + uri + m.group(2), text)
    if n != 1:
        sys.exit(f"{path}: expected one tag marked data-art=\"{art}\", found {n}")
    if new != text:
        path.write_text(new, encoding="utf-8", newline="\n")
    return new != text


def main():
    banner, icon = Image.open(BANNER).convert("RGBA"), Image.open(ICON).convert("RGBA")
    if icon.size[0] != icon.size[1]:
        sys.exit("assets/chodeicon.png must be square")

    icon.save(ROOT / "chode" / "chode.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])

    social = Image.new("RGB", (1280, 640), (0, 0, 0))
    fit = on_black(banner).resize((1280, round(1280 * banner.size[1] / banner.size[0])), Image.LANCZOS)
    social.paste(fit, (0, (640 - fit.size[1]) // 2))
    social.save(ROOT / "assets" / "chodesocial.png", optimize=True)

    wide = on_black(banner).resize((SITE_BANNER_WIDTH, round(SITE_BANNER_WIDTH * banner.size[1] / banner.size[0])), Image.LANCZOS)
    small = icon.resize((64, 64), Image.LANCZOS)
    site, deck = ROOT / "site" / "index.html", ROOT / "chode" / "deck_page.py"
    changed = [
        embed(site, "banner", data_uri(wide, "WEBP", quality=72, method=6)),
        embed(site, "favicon", data_uri(icon.resize((48, 48), Image.LANCZOS), "PNG", optimize=True)),
        embed(site, "icon", data_uri(small, "WEBP", quality=82, method=6)),
        embed(deck, "icon", data_uri(small, "WEBP", quality=82, method=6)),
    ]
    print(f"chode/chode.ico, assets/chodesocial.png written; {sum(changed)} embedded picture(s) updated; "
          f"site/index.html is {len(site.read_bytes()) / 1024:.0f} KB")


if __name__ == "__main__":
    main()
