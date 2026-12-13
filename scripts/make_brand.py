#!/usr/bin/env python3
"""Regenerate CHODE's own brand assets (banner + icon) with the built-in generator.

    python scripts/make_brand.py [--font path/to/Heavy.ttf]

Outputs: assets/banner.png, assets/banner.svg, assets/icon.svg, assets/icon.png, assets/social.png
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from chode import TAGLINE  # noqa: E402
from chode.banner import collision_png, collision_svg, find_font, icon_svg, mark_svg  # noqa: E402

MAGENTA, CYAN = "#ff3fb3", "#2ee6ff"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", help="heavy display font (.ttf/.otf)")
    args = ap.parse_args()
    font = args.font or find_font()
    out = ROOT / "assets"
    out.mkdir(exist_ok=True)
    tag = f"code {TAGLINE.replace('code ', '', 1)}"
    print("font:", font or "(Pillow default)")
    print("svg :", collision_svg("CHAD", "CODE", "CHODE", tag, out / "banner.svg", MAGENTA, CYAN, seed=42,
                                 subtitle="the coding harness that keeps your repo in ORDER"))
    png = collision_png("CHAD", "CODE", "CHODE", tag, out / "banner.png", MAGENTA, CYAN, seed=42, font_path=font,
                        subtitle="the coding harness that keeps your repo in ORDER")
    print("png :", png or "(Pillow missing — skipped)")
    social = collision_png("CHAD", "CODE", "CHODE", tag, out / "social.png", MAGENTA, CYAN, width=1280, height=640,
                           seed=42, font_path=font)
    print("og  :", social or "(skipped)")
    print("icon:", icon_svg(out / "icon.svg", MAGENTA, CYAN))
    try:
        import math
        from PIL import Image, ImageDraw, ImageFilter
        S, k = 512, 4  # draw at 4x, shrink for smooth edges

        def layer():
            return Image.new("RGBA", (S * k, S * k), (0, 0, 0, 0))

        def stroke(col):
            im = layer(); d = ImageDraw.Draw(im)
            d.arc([106 * k, 106 * k, 406 * k, 406 * k], 40, 320, fill=col, width=64 * k)
            for ang in (40, 320):
                x, y = 256 + 150 * math.cos(math.radians(ang)), 256 + 150 * math.sin(math.radians(ang))
                d.ellipse([(x - 32) * k, (y - 32) * k, (x + 32) * k, (y + 32) * k], fill=col)
            return im

        mask = layer(); ImageDraw.Draw(mask).rectangle([0, 0, 256 * k, S * k], fill=(255, 255, 255, 255))
        mark = Image.composite(stroke((255, 63, 179, 255)), stroke((46, 230, 255, 255)), mask.split()[3])
        chev = layer(); d = ImageDraw.Draw(chev)
        pts = [(232 * k, 212 * k), (290 * k, 256 * k), (232 * k, 300 * k)]
        d.line(pts, fill=(255, 255, 255, 255), width=30 * k)
        for x, y in pts:
            d.ellipse([x - 15 * k, y - 15 * k, x + 15 * k, y + 15 * k], fill=(255, 255, 255, 255))
        img = layer()
        ImageDraw.Draw(img).rounded_rectangle([0, 0, S * k - 1, S * k - 1], radius=112 * k, fill=(11, 11, 16, 255))
        img.alpha_composite(mark.filter(ImageFilter.GaussianBlur(14 * k)))
        img.alpha_composite(mark); img.alpha_composite(chev)
        img.resize((S, S), Image.LANCZOS).save(out / "icon.png")
        print("icon:", out / "icon.png")
    except Exception as e:  # pragma: no cover
        print("icon.png skipped:", e)

    # stamp the new mark in the top-left corner of the banner art
    try:
        from PIL import Image
        icon = Image.open(out / "icon.png").convert("RGBA")
        for name in ("banner.png", "social.png"):
            f = out / name
            if f.exists():
                im = Image.open(f).convert("RGBA")
                sz = max(64, im.width // 9)
                im.alpha_composite(icon.resize((sz, sz), Image.LANCZOS), (sz // 3, sz // 3))
                im.convert("RGB").save(f)
        svg = out / "banner.svg"
        t = svg.read_text(encoding="utf-8")
        if "chode-mark" not in t:
            import re
            w = int(re.search(r'width="(\d+)"', t).group(1))
            sc = (w / 9) / 512
            g = (f'<g id="chode-mark" transform="translate({w/27:.0f},{w/27:.0f}) scale({sc:.4f})">'
                 f'<rect width="512" height="512" rx="112" fill="#0b0b10"/>{mark_svg(MAGENTA, CYAN, "bm")}</g>')
            svg.write_text(t.replace("</svg>", g + "</svg>", 1), encoding="utf-8")
    except Exception as e:  # pragma: no cover
        print("banner stamp skipped:", e)


if __name__ == "__main__":
    main()
