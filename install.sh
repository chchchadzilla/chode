#!/usr/bin/env sh
# CHODE one-line installer for macOS and Linux:
#
#   curl -fsSL https://raw.githubusercontent.com/chchchadzilla/chode/main/install.sh | sh
#
# It installs the `chode` command from GitHub's zip of the main branch (no git needed), with pipx if you have it,
# otherwise with pip for your user. Where the system forbids that (Debian, Ubuntu, Homebrew Python: "externally
# managed"), it makes a private environment in ~/.local/share/chode and links `chode` into ~/.local/bin.
# It never uses sudo. Set CHODE_VERSION=v2.0.1 to install that tagged version instead of the newest.
set -e

SRC="https://github.com/chchchadzilla/chode/archive/refs/heads/main.zip"
case "${CHODE_VERSION:-}" in
  "") ;;
  v[0-9]*.[0-9]*.[0-9]*|[0-9]*.[0-9]*.[0-9]*)
    case "$CHODE_VERSION" in *[!A-Za-z0-9.-]*) echo "  (ignoring CHODE_VERSION: it does not look like v1.2.3)" ;;
      v*) SRC="https://github.com/chchchadzilla/chode/archive/refs/tags/$CHODE_VERSION.zip" ;;
      *)  SRC="https://github.com/chchchadzilla/chode/archive/refs/tags/v$CHODE_VERSION.zip" ;;
    esac ;;
  *) echo "  (ignoring CHODE_VERSION: it does not look like v1.2.3)" ;;
esac

echo ""
echo "  CHODE - code thicc like a tuna can"
echo ""

PY=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 3)' >/dev/null 2>&1; then
    PY="$cand"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "  x CHODE needs Python 3.9 or newer, and none was found."
  echo "    macOS:          brew install python3     (or: xcode-select --install)"
  echo "    Ubuntu/Debian:  sudo apt install python3 python3-pip python3-venv"
  echo "    then run this line again."
  exit 1
fi

HOW=""
RUN="chode"
if command -v pipx >/dev/null 2>&1; then
  pipx install --force "$SRC" && HOW="pipx"
else
  LOG="$(mktemp)"
  if "$PY" -m pip install --user --upgrade "$SRC" >"$LOG" 2>&1; then
    HOW="pip"
  elif grep -q "externally-managed-environment" "$LOG"; then
    # This system does not let pip install into it. A private environment needs no sudo and touches nothing else.
    VENV="${XDG_DATA_HOME:-$HOME/.local/share}/chode/venv"
    BIN="$HOME/.local/bin"
    echo "  this system keeps its Python locked, so CHODE gets its own private one in $VENV"
    if "$PY" -m venv "$VENV" >>"$LOG" 2>&1 && "$VENV/bin/python" -m pip install --upgrade "$SRC" >>"$LOG" 2>&1; then
      mkdir -p "$BIN"
      ln -sf "$VENV/bin/chode" "$BIN/chode"
      HOW="its own environment"
      RUN="$BIN/chode"
    else
      echo "  x that did not work either. Two ways to fix it, pick one:"
      echo "      1. install pipx, then run this line again:    sudo apt install pipx     (macOS: brew install pipx)"
      echo "      2. install the venv module, then run again:   sudo apt install python3-venv"
      echo "    (the full messages are in $LOG)"
      exit 1
    fi
  else
    cat "$LOG"
    echo ""
    echo "  x the install failed (see the messages above). CHODE was NOT installed."
    rm -f "$LOG"
    exit 1
  fi
  rm -f "$LOG"
fi
if [ -z "$HOW" ]; then
  echo ""
  echo "  x the install failed (see the messages above). CHODE was NOT installed."
  exit 1
fi

VERSION=""
if command -v chode >/dev/null 2>&1; then
  VERSION="$(chode version 2>/dev/null | head -n 1 | sed -n 's/[^0-9]*\([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\).*/\1/p')"
elif [ "$RUN" != "chode" ] && [ -x "$RUN" ]; then
  VERSION="$("$RUN" version 2>/dev/null | head -n 1 | sed -n 's/[^0-9]*\([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\).*/\1/p')"
fi

echo ""
echo "  + CHODE${VERSION:+ $VERSION} is installed (with $HOW)."
if command -v chode >/dev/null 2>&1; then
  echo "    Start it: type  chode  in any folder."
else
  echo "    Start it: open a NEW terminal and type  chode  in any folder."
  echo "    (if it says 'not found', add ~/.local/bin to your PATH, or run:  $PY -m chode)"
fi
echo "    The first run needs no setup: press Enter, then say what you want built."
echo ""
