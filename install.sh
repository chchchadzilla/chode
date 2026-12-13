#!/usr/bin/env sh
# CHODE one-line installer for macOS and Linux:
#
#   curl -fsSL https://raw.githubusercontent.com/chchchadzilla/chode/main/install.sh | sh
#
# It installs the `chode` command from GitHub's zip of the main branch (no git needed), with pipx if you have it,
# otherwise with pip for your user. Where that cannot work (the system's Python is locked: Debian, Ubuntu, Homebrew
# "externally managed"; this Python has no pip; you are inside a virtual environment), it makes a private
# environment in ~/.local/share/chode and links `chode` into ~/.local/bin.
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

own_environment() {
  # A private environment needs no sudo and touches nothing else on the system. $1 says why it is needed.
  VENV="${XDG_DATA_HOME:-$HOME/.local/share}/chode/venv"
  BIN="$HOME/.local/bin"
  echo "  $1, so CHODE gets a private environment of its own in $VENV"
  if "$PY" -m venv "$VENV" >>"$LOG" 2>&1 && "$VENV/bin/python" -m pip install --upgrade "$SRC" >>"$LOG" 2>&1; then
    mkdir -p "$BIN"
    ln -sf "$VENV/bin/chode" "$BIN/chode"
    HOW="its own environment"
    RUN="$BIN/chode"
    return 0
  fi
  echo "  x that did not work either. Two ways to fix it, pick one:"
  echo "      1. install pipx, then run this line again:    sudo apt install pipx     (macOS: brew install pipx)"
  echo "      2. install the venv module, then run again:   sudo apt install python3-venv"
  echo "    (the full messages are in $LOG)"
  exit 1
}

if command -v pipx >/dev/null 2>&1; then
  pipx install --force "$SRC" && HOW="pipx"
else
  LOG="$(mktemp)"
  if [ -n "${VIRTUAL_ENV:-}" ]; then
    # pip --user is refused inside a virtual environment, and installing INTO it would tie CHODE to one project
    own_environment "you are inside a virtual environment ($VIRTUAL_ENV)"
  elif "$PY" -m pip install --user --upgrade "$SRC" >"$LOG" 2>&1; then
    HOW="pip"
  elif grep -q "externally-managed-environment" "$LOG"; then
    own_environment "this system keeps its Python locked"
  elif grep -q "No module named pip" "$LOG"; then
    own_environment "this Python came without pip"
  elif grep -q "User site-packages are not visible" "$LOG"; then
    own_environment "this Python is a virtual environment"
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
  case "$HOW" in
    pip)  echo "    (if it says 'not found', add ~/.local/bin to your PATH, or run:  $PY -m chode)" ;;
    pipx) echo "    (if it says 'not found', run:  pipx ensurepath   then open a new terminal)" ;;
    *)    echo "    (if it says 'not found', add ~/.local/bin to your PATH, or use its full name:  $RUN)" ;;
  esac
fi
echo "    The first run needs no setup: press Enter, then say what you want built."
echo ""
