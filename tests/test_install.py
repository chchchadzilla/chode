"""The installers, driven for real with stand-in `python`, `pip`, `pipx` and `winget` commands.

install.sh runs under the system's sh. install.ps1 runs under PowerShell 7 when one is installed (`pwsh`); the
real target, Windows PowerShell 5.1 with winget and shortcuts, cannot be exercised off Windows, so the script is
also parsed for syntax 5.1 does not have and its Windows-only steps are checked in their print-only mode."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PWSH = shutil.which("pwsh") or next((p for p in (os.environ.get("CHODE_TEST_PWSH", ""),
                                                 "/tmp/claude-0/s/101081965048/scratchpad/pwsh/bin/pwsh") if p and Path(p).exists()), None)
posix = pytest.mark.skipif(os.name == "nt", reason="the stand-in commands are sh scripts")
needs_pwsh = pytest.mark.skipif(os.name == "nt" or not PWSH, reason="needs PowerShell 7 (pwsh) on a POSIX system")

FAKE_PY = r'''#!/bin/sh
echo "${0##*/} $*" >> "$FAKE_LOG"
case "$*" in
  *"sys.version_info >= (3, 9)"*) [ "${FAKE_PY_OLD:-0}" = "1" ] && exit 3; exit 0 ;;
  *"sysconfig.get_paths"*) exit "${FAKE_PY_READONLY:-0}" ;;
  *"-m pip --version"*) exit 0 ;;
  *"-m pip install"*)
    case "${FAKE_PIP:-ok}" in
      pep668) echo "error: externally-managed-environment" >&2; exit 1 ;;
      nopip) echo "/usr/bin/python3: No module named pip" >&2; exit 1 ;;
      invenv) echo "ERROR: Can not perform a '--user' install. User site-packages are not visible in this virtualenv." >&2; exit 1 ;;
      fail) echo "ERROR: pip exploded" >&2; exit 1 ;;
    esac
    echo "Successfully installed chode"; exit 0 ;;
  *"-m venv"*)
    [ "${FAKE_VENV:-ok}" = "fail" ] && { echo "ensurepip is not available" >&2; exit 1; }
    for d; do :; done
    mkdir -p "$d/bin"
    printf '#!/bin/sh\necho "venv-python $*" >> "$FAKE_LOG"\nexit 0\n' > "$d/bin/python"
    printf '#!/bin/sh\necho "CHODE 2.0.1 - code thicc like a tuna can"\n' > "$d/bin/chode"
    chmod +x "$d/bin/python" "$d/bin/chode"; exit 0 ;;
  *"-m chode version"*) echo "CHODE 2.0.1 - code thicc like a tuna can"; exit 0 ;;
  *"write(sys.executable)"*) for d; do :; done; printf '%s' "${FAKE_PY_PATH:-/fake/Python313/python.exe}" > "$d"; exit 0 ;;
  *"chode.ico"*) for d; do :; done; printf '%s' "${FAKE_ICO:-}" > "$d"; exit 0 ;;
  *"print(sys.executable)"*) echo "GARBLED-BY-THE-CONSOLE"; exit 0 ;;
esac
exit 0
'''
FAKE_TOOL = '#!/bin/sh\necho "${0##*/} $*" >> "$FAKE_LOG"\nexit "${FAKE_TOOL_EXIT:-0}"\n'
FAKE_CHODE = '#!/bin/sh\necho "CHODE 2.0.1 - code thicc like a tuna can"\n'


def fakes(tmp_path, *names):
    d = tmp_path / "bin"
    shutil.rmtree(d, ignore_errors=True)        # each run gets exactly the commands it names
    d.mkdir()
    for n in names:
        body = FAKE_PY if n in ("python", "python3", "py") else FAKE_CHODE if n == "chode" else FAKE_TOOL
        (d / n).write_text(body, encoding="utf-8")
        (d / n).chmod(0o755)
    return d


def run(cmd, tmp_path, path, **env):
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True, exist_ok=True)
    log = tmp_path / "log.txt"
    log.write_text("", encoding="utf-8")        # each run's own record of the commands it called
    e = {"PATH": path, "HOME": str(home), "FAKE_LOG": str(log), "TMPDIR": str(tmp_path), "PROCESSOR_ARCHITECTURE": "AMD64",
         "CHODE_HOME": str(home / ".chode")}
    e.update(env)
    p = subprocess.run(cmd, cwd=str(tmp_path), env=e, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
    return p.returncode, p.stdout + p.stderr, log.read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# install.sh
# --------------------------------------------------------------------------

def sh(tmp_path, *names, **env):
    return run(["/bin/sh", str(ROOT / "install.sh")], tmp_path, f"{fakes(tmp_path, *names)}:/usr/bin:/bin", **env)


@posix
def test_sh_installs_from_the_zip_with_pip_and_says_how_to_start(tmp_path):
    code, out, log = sh(tmp_path, "python3", "chode")
    assert code == 0 and "+ CHODE 2.0.1 is installed (with pip)." in out and "type  chode  in any folder" in out
    assert "python3 -m pip install --user --upgrade https://github.com/chchchadzilla/chode/archive/refs/heads/main.zip" in log
    assert "git+" not in (ROOT / "install.sh").read_text(encoding="utf-8") and "sudo " not in log        # no git, no sudo
    assert "needs no setup" in out and "chode setup" not in out
    code, out, log = sh(tmp_path, "python3", CHODE_VERSION="v2.0.1")
    assert "archive/refs/tags/v2.0.1.zip" in log and "open a NEW terminal" in out
    code, out, log = sh(tmp_path, "python3", CHODE_VERSION="2.0.1")
    assert "archive/refs/tags/v2.0.1.zip" in log
    code, out, log = sh(tmp_path, "python3", CHODE_VERSION="main; rm -rf ~")
    assert "ignoring CHODE_VERSION" in out and log.strip().endswith("refs/heads/main.zip")


@posix
def test_sh_on_a_locked_system_python_makes_a_private_environment(tmp_path):
    code, out, log = sh(tmp_path, "python3", FAKE_PIP="pep668")
    link = tmp_path / "home" / ".local" / "bin" / "chode"
    assert code == 0 and "installed (with its own environment)" in out and "CHODE 2.0.1" in out
    assert link.is_symlink() and os.access(link, os.X_OK) and "venv-python -m pip install --upgrade https://github.com" in log
    assert "Traceback" not in out and "externally-managed" not in out               # the pip wall of text is not shown
    shutil.rmtree(tmp_path / "home")
    code, out, log = sh(tmp_path, "python3", FAKE_PIP="pep668", FAKE_VENV="fail")
    assert code == 1 and "Two ways to fix it" in out and "is installed" not in out


@posix
def test_sh_without_pip_or_inside_a_virtual_environment_also_gets_its_own_environment(tmp_path):
    """Both used to end in pip's wall of text and "CHODE was NOT installed"."""
    link = tmp_path / "home" / ".local" / "bin" / "chode"
    for how, why in (("nopip", "came without pip"), ("invenv", "is a virtual environment")):
        shutil.rmtree(tmp_path / "home", ignore_errors=True)
        code, out, log = sh(tmp_path, "python3", FAKE_PIP=how)
        assert code == 0 and why in out and "installed (with its own environment)" in out and link.is_symlink(), out
        assert "No module named" not in out and "Can not perform" not in out
        # the hint names something that works: `python3 -m chode` would not, the package is not in that Python
        assert "python3 -m chode" not in out and f"use its full name:  {link}" in out
    shutil.rmtree(tmp_path / "home", ignore_errors=True)
    code, out, log = sh(tmp_path, "python3", VIRTUAL_ENV="/home/me/proj/.venv")
    assert code == 0 and "inside a virtual environment (/home/me/proj/.venv)" in out and link.is_symlink()
    assert "pip install --user" not in log                            # not even tried: it cannot work there
    code, out, log = sh(tmp_path, "pipx", "python3")
    assert code == 0 and "pipx ensurepath" in out and "python3 -m chode" not in out
    code, out, log = sh(tmp_path, "python3")
    assert code == 0 and "or run:  python3 -m chode" in out          # a plain pip install: that one is right


@posix
def test_sh_never_claims_success_when_it_failed(tmp_path):
    code, out, log = sh(tmp_path, "python3", FAKE_PIP="fail")
    assert code == 1 and "pip exploded" in out and "CHODE was NOT installed" in out and "is installed" not in out
    code, out, log = sh(tmp_path, "python3", "python", FAKE_PY_OLD="1")       # every Python on the PATH is too old
    assert code == 1 and "needs Python 3.9 or newer" in out and "pip install" not in log
    code, out, log = sh(tmp_path, "pipx", "python3", "chode")
    assert code == 0 and "installed (with pipx)" in out and "pipx install --force https://github.com" in log and "pip install --user" not in log
    code, out, log = sh(tmp_path, "pipx", "python3", FAKE_TOOL_EXIT="1")
    assert code == 1 and "is installed" not in out


# --------------------------------------------------------------------------
# install.ps1
# --------------------------------------------------------------------------

def test_ps1_is_plain_ascii_and_touches_neither_registry_nor_path():
    text = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert all(ord(c) < 128 for c in text), "Windows PowerShell 5.1 misreads non-ASCII in a script without a BOM"
    low = text.lower()
    for forbidden in ("hkcu:", "hklm:", "set-itemproperty", "new-itemproperty", "setenvironmentvariable", "reg add", "-executionpolicy"):
        assert forbidden not in low
    assert "Python Software Foundation" in text and "/quiet" in text and "InstallAllUsers=0" in text
    # Python's own docs: InstallLauncherAllUsers defaults to 1, and the launcher for all users needs an administrator
    assert "InstallLauncherAllUsers=0" in text and "print(sys.executable)" not in text
    assert "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-$suffix.exe" in text and '$PyVersion = "3.13.17"' in text
    assert "Python.Python.3.13" in text and "&&" not in text and " ?? " not in text and "?." not in text


def ps(tmp_path, *names, how="file", **env):
    script = str(ROOT / "install.ps1")
    cmd = [PWSH, "-NoLogo", "-NoProfile", "-NonInteractive"]
    cmd += ["-File", script] if how == "file" else ["-Command", f"Get-Content -Raw '{script}' | Invoke-Expression"]
    return run(cmd, tmp_path, str(fakes(tmp_path, *names)), **env)


@needs_pwsh
def test_ps1_has_no_syntax_that_windows_powershell_5_lacks(tmp_path):
    check = ("$e=$null;$t=$null;$a=[System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$t,[ref]$e);"
             "$bad=$a.FindAll({param($n) $n -is [System.Management.Automation.Language.TernaryExpressionAst] -or "
             "$n -is [System.Management.Automation.Language.PipelineChainAst]},$true);"
             "$q=@($t | Where-Object { $_.Kind -in 'QuestionDot','QuestionLBracket','QuestionQuestion','QuestionQuestionEquals' });"
             "Write-Output ('errors=' + $e.Count + ' newsyntax=' + ($bad.Count + $q.Count))") % (ROOT / "install.ps1")
    code, out, _ = run([PWSH, "-NoLogo", "-NoProfile", "-Command", check], tmp_path, "/usr/bin:/bin")
    assert "errors=0 newsyntax=0" in out, out


@needs_pwsh
@pytest.mark.parametrize("how", ["file", "iex"])
def test_ps1_with_python_present_installs_and_says_how_to_start(tmp_path, how):
    code, out, log = ps(tmp_path, "python", how=how)
    assert "+ CHODE 2.0.1 is installed (with pip)." in out and "needs no setup" in out and "chode setup" not in out, out
    assert "python -m pip install --upgrade https://github.com/chchchadzilla/chode/archive/refs/heads/main.zip" in log
    assert "--user" not in log and "winget" not in log and "would" not in out       # a writable Python: no --user, no bootstrap
    assert "Successfully installed chode" in out                                    # pip's own words reach the screen …
    assert out.count("is installed") == 1                                           # … without becoming the result


@needs_pwsh
def test_ps1_branches(tmp_path):
    code, out, log = ps(tmp_path, "python", FAKE_PY_READONLY="4")
    assert "pip install --upgrade --user https://" in log                           # a Python you can't write to → --user
    code, out, log = ps(tmp_path, "python", CHODE_VERSION="v2.0.1")
    assert "archive/refs/tags/v2.0.1.zip" in log
    code, out, log = ps(tmp_path, "python", CHODE_VERSION="x'; Remove-Item -Recurse $HOME; '")
    assert "ignoring CHODE_VERSION" in out and "refs/heads/main.zip" in log
    code, out, log = ps(tmp_path, "python", FAKE_PIP="fail")
    assert "CHODE was NOT installed" in out and "is installed" not in out and "pip exploded" in out
    code, out, log = ps(tmp_path, "py")                                             # only the py launcher
    assert "py -3 -m pip install" in log and "is installed (with pip)" in out
    code, out, log = ps(tmp_path, "pipx", "python", "chode")
    assert "pipx install --force https://github.com" in log and "installed (with pipx)" in out and "-m pip install" not in log
    code, out, log = ps(tmp_path, "pipx", "python", FAKE_TOOL_EXIT="1")
    assert "CHODE was NOT installed" in out and "is installed" not in out


@needs_pwsh
def test_ps1_gets_python_when_there_is_none(tmp_path):
    switches = "/quiet InstallAllUsers=0 InstallLauncherAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0"
    winget = ("would run: winget install -e --id Python.Python.3.13 --scope user --accept-package-agreements "
              "--accept-source-agreements --override " + switches)
    code, out, log = ps(tmp_path, "winget", CHODE_INSTALL_DRYRUN="1")               # no python at all, winget present
    assert "this computer has none" in out and winget in out and "is installed" not in out and "pip" not in log and "winget" not in log
    code, out, log = ps(tmp_path, "python", "winget", FAKE_PY_OLD="1", CHODE_INSTALL_DRYRUN="1")   # a Python that is too old counts as none
    assert winget in out and "pip install" not in log
    code, out, log = ps(tmp_path, "python", FAKE_PY_OLD="1", CHODE_INSTALL_DRYRUN="1")       # no winget → python.org
    assert "would download: https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe" in out
    assert "would run: python-3.13.17-amd64.exe " + switches in out             # the same switches either way: no admin prompt
    code, out, log = ps(tmp_path, "python", FAKE_PY_OLD="1", CHODE_INSTALL_DRYRUN="1", PROCESSOR_ARCHITECTURE="ARM64")
    assert "python-3.13.17-arm64.exe" in out
    code, out, log = ps(tmp_path, "python", FAKE_PY_OLD="1", CHODE_INSTALL_DRYRUN="1", PROCESSOR_ARCHITECTURE="x86")
    assert "don't have an installer for this kind of processor" in out and "would download" not in out
    code, out, log = ps(tmp_path, "python", FAKE_PY_OLD="1")                        # for real, off Windows: it must not pretend
    assert "CHODE was NOT installed" in out and "is installed" not in out


@needs_pwsh
def test_ps1_shortcuts_are_exact_optional_and_recorded_nowhere_in_dry_run(tmp_path):
    code, out, log = ps(tmp_path, "python", CHODE_INSTALL_DRYRUN="1")
    line = next(ln for ln in out.splitlines() if "would make the shortcut" in ln)
    assert line.strip().endswith('CHODE.lnk -> cmd.exe /k ""/fake/Python313/python.exe" -m chode" (starts in ' + str(tmp_path / "home" / "CHODE") + ")") \
        or 'cmd.exe /k ""/fake/Python313/python.exe" -m chode"' in line, line
    assert "double-click CHODE on your Desktop" in out and not (tmp_path / "home" / ".chode" / "installed.json").exists()
    code, out, log = ps(tmp_path, "python", CHODE_INSTALL_DRYRUN="1", CHODE_NO_SHORTCUTS="1")
    assert "would make the shortcut" not in out and "is installed" in out and "double-click" not in out
    # a profile folder with an accent in its name reaches the shortcut exactly (it is read from a UTF-8 file,
    # never off the console, where Windows PowerShell 5.1 garbles it)
    accented = "C:/Users/Zo\u00eb Mu\u00f1oz/AppData/Local/Programs/Python/Python313/python.exe"
    code, out, log = ps(tmp_path, "python", CHODE_INSTALL_DRYRUN="1", FAKE_PY_PATH=accented)
    line = next(ln for ln in out.splitlines() if "would make the shortcut" in ln)
    assert f'cmd.exe /k ""{accented}" -m chode"' in line and "GARBLED" not in out, line
    # the shortcut carries CHODE's own picture, found inside the installed package; none found is not an error
    assert "would give the shortcut this picture" not in out
    ico = "C:/Users/Zo\u00eb Mu\u00f1oz/AppData/Roaming/Python/Python313/site-packages/chode/chode.ico"
    code, out, log = ps(tmp_path, "python", CHODE_INSTALL_DRYRUN="1", FAKE_ICO=ico)
    assert f"would give the shortcut this picture: {ico}" in out and "would make the shortcut" in out, out
    text = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert '$s.IconLocation = "$icon,0"' in text and "Test-Path -LiteralPath $icon" in text
    code, out, log = ps(tmp_path, "python")                                         # off Windows there is nothing to click
    assert "would make" not in out and "double-click" not in out and "type  python -m chode  in any folder" in out
