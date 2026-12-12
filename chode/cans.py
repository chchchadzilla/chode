"""Tuna cans — CHODE's unit of account.

A repo's ORDER score is read in cans (five is a full shelf). Shipping stacks a can, a release stacks a
six-pack, and the stack lives in ~/.chode/cans.json so it survives the session.
"""
import json
import time
from pathlib import Path

from .paths import CONFIG_DIR

CAN, GAP = "🥫", "·"
SHELF = 5
SIX_PACK = 6
CANS_FILE = CONFIG_DIR / "cans.json"
session = {"stacked": 0}


def for_score(score):
    """0-100 → 0-5 cans. Five means 90+: the full tuna can."""
    return max(0, min(SHELF, (int(score) + 10) // 20))


def bar(score):
    n = for_score(score)
    return CAN * n + GAP * (SHELF - n)


def _load():
    try:
        data = json.loads(CANS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("total"), int):
            data.setdefault("log", [])
            return data
    except Exception:
        pass
    return {"total": 0, "log": []}


def total():
    return _load()["total"]


def stack(n, why):
    """Add n cans. Returns the new total (never raises: a full disk must not break a ship)."""
    data = _load()
    data["total"] += n
    data["log"] = (data["log"] + [[int(time.time()), n, str(why)[:80], Path.cwd().name]])[-60:]
    session["stacked"] += n
    try:
        CANS_FILE.parent.mkdir(parents=True, exist_ok=True)
        CANS_FILE.write_text(json.dumps(data), encoding="utf-8")
    except Exception:
        pass
    return data["total"]


def line(n, why):
    """Stack n cans and return the one-line receipt for a report."""
    t = stack(n, why)
    what = "a six-pack" if n == SIX_PACK else f"+{n} can{'s' if n != 1 else ''}"
    return f"{CAN} {what} — {t} on the shelf"


def _ago(ts):
    s = max(0, time.time() - ts)
    for unit, secs in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= secs:
            return f"{int(s // secs)}{unit} ago"
    return "just now"


def shelf(width=12):
    """The stack, drawn."""
    data = _load()
    t = data["total"]
    if not t:
        return (f"  {GAP * SHELF}  the shelf is empty.\n"
                f"  /ship stacks a can · /release stacks a six-pack · a repo at ORDER {CAN * SHELF} is a full shelf")
    rows = []
    shown = min(t, width * 4)
    for start in range(0, shown, width):
        rows.append("  " + CAN * min(width, shown - start))
    if t > shown:
        rows.append(f"  … and {t - shown} more in the pantry")
    out = [f"  {t} can{'s' if t != 1 else ''} on the shelf"] + rows
    for ts, n, why, proj in reversed(data["log"][-3:]):
        out.append(f"  {'+' + str(n):>3}  {why}  ({proj}, {_ago(ts)})")
    return "\n".join(out)
