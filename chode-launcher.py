#!/usr/bin/env python3
"""chode-launcher.py — run CHODE straight from a git checkout, no install needed.

    python3 chode-launcher.py            # menu
    python3 chode-launcher.py -p "hi"    # one-shot

Optional terminal splash video: drop an .mp4 at ~/.chode/splash.mp4 (needs ffmpeg).
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent.resolve()


def _splash():
    if os.environ.get("CHODE_NO_SPLASH") == "1" or not sys.stdout.isatty():
        return
    splash = Path(os.environ.get("CHODE_SPLASH") or (Path.home() / ".chode" / "splash.mp4"))
    if not splash.exists():
        splash = HERE / "splash.mp4"
    if not splash.exists():
        return
    player = HERE / "chode_splash.py"
    try:
        if shutil.which("ffmpeg") and player.exists():
            subprocess.run([sys.executable, str(player), str(splash)], check=False)
        elif shutil.which("mpv"):
            subprocess.run(["mpv", "--vo=tct", "--really-quiet", "--length=10", str(splash)], check=False)
    except Exception:
        pass


def main():
    try:
        import requests  # noqa: F401
    except ImportError:
        print("CHODE needs one package. Installing it now:  pip install requests")
        in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
        subprocess.call([sys.executable, "-m", "pip", "install"] + ([] if in_venv else ["--user"]) + ["requests"])
        if not in_venv:
            import site
            site.addsitedir(site.getusersitepackages())   # a user site created just now isn't on sys.path yet
        import importlib
        importlib.invalidate_caches()
        try:
            import requests  # noqa: F401
        except ImportError:
            print("Could not install `requests`. Run:  " + os.path.basename(sys.executable) + " -m pip install requests   then start CHODE again.")
            sys.exit(1)
    _splash()
    os.environ["CHODE_LAUNCHER"] = str(HERE / "chode-launcher.py")   # hints then name a command that exists here
    sys.path.insert(0, str(HERE))
    from chode.cli import main as chode_main
    chode_main()


if __name__ == "__main__":
    main()
