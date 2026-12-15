# CHODE one-line installer for Windows (Windows PowerShell 5.1 or newer):
#
#   irm https://raw.githubusercontent.com/chchchadzilla/chode/main/install.ps1 | iex
#
# What it does, in order:
#   1. Finds Python 3.9+. If there is none, it asks, then gets Python 3.13 for you: with winget when Windows has it,
#      otherwise the official installer from python.org (checked: it must be signed by the Python Software Foundation).
#      Per-user, no administrator rights.
#   2. Installs CHODE from GitHub's zip of the main branch with pip (or pipx if you have it). No git needed.
#      Set $env:CHODE_VERSION = "v2.0.2" first to install that tagged version instead.
#   3. Makes a "CHODE" shortcut on the Desktop and in the Start menu, and a projects folder Documents\CHODE.
#      Set $env:CHODE_NO_SHORTCUTS = "1" to skip. What it made is written to ~\.chode\installed.json so that
#      `chode uninstall` can remove exactly that.
# It never edits the registry or your PATH itself, and it sends nothing anywhere.
#
# $env:CHODE_INSTALL_DRYRUN = "1" prints what steps 1 and 3 would do without doing them (used by the tests).
# Plain ASCII on purpose: Windows PowerShell 5.1 misreads other characters in a script without a byte-order mark.

& {
  $PyVersion = "3.13.17"
  $WingetId = "Python.Python.3.13"
  $Dry = ($env:CHODE_INSTALL_DRYRUN -eq "1")
  $OnWindows = ($env:OS -eq "Windows_NT")

  function Say([string]$t) { Write-Host $t }

  function Test-Python([string]$exe, [string[]]$rest) {
    # True when this command is a Python that runs and is 3.9 or newer. The Microsoft Store stub named python.exe
    # exists on machines WITHOUT Python; it fails here, which is what we want.
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { return $false }
    try { & $exe @rest -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 3)" *> $null } catch { return $false }
    return ($LASTEXITCODE -eq 0)
  }

  function Find-Python {
    # `python` first (an active venv wins), then the py launcher, then where a per-user install lands. The last one
    # matters right after we installed Python: this window's PATH does not know about it yet.
    $cands = @(@{ Exe = "python"; Rest = @() }, @{ Exe = "py"; Rest = @("-3") })
    if ($env:LOCALAPPDATA) {
      $found = @(Get-ChildItem -Path (Join-Path $env:LOCALAPPDATA "Programs\Python") -Filter "python.exe" -Recurse -Depth 1 -ErrorAction SilentlyContinue |
                 Sort-Object { $n = 0; if ($_.Directory.Name -match "Python3(\d+)") { $n = [int]$Matches[1] }; $n } -Descending)
      foreach ($f in $found) { $cands += @{ Exe = $f.FullName; Rest = @() } }
    }
    foreach ($c in $cands) {
      if (Test-Python $c.Exe $c.Rest) { return $c }
    }
    return $null
  }

  function Confirm-Step([string]$question) {
    # Default yes. With nobody at the keyboard (a pipe, a script), go ahead.
    $redirected = $false
    try { $redirected = [Console]::IsInputRedirected } catch { $redirected = $true }
    if ($redirected -or $env:CHODE_YES -eq "1") { return $true }
    $ans = Read-Host "$question [Y/n]"
    return (-not ($ans -match "^\s*[nN]"))
  }

  function Install-Python {
    Say "  CHODE needs Python 3.9 or newer, and this computer has none."
    Say "  I can get Python $PyVersion for you: only for your user account, no administrator rights."
    if (-not (Confirm-Step "  Install Python now?")) {
      Say "  OK, not installing it. Get Python from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'),"
      Say "  then run this again."
      return $false
    }
    # What the Python installer is told, however it is started. Everything is for this user only, so Windows never
    # asks for an administrator: InstallLauncherAllUsers defaults to 1 (the py launcher for ALL users, which
    # needs one) and has to be switched off as well. PrependPath defaults to 0: without it `python` is not found.
    $iargs = @("/quiet", "InstallAllUsers=0", "InstallLauncherAllUsers=0", "PrependPath=1", "Include_launcher=1", "Include_test=0")
    if (Get-Command winget -ErrorAction SilentlyContinue) {
      $wargs = @("install", "-e", "--id", $WingetId, "--scope", "user", "--accept-package-agreements", "--accept-source-agreements",
                 "--override", ($iargs -join " "))
      if ($Dry) { Say ("  would run: winget " + ($wargs -join " ")); return $false }
      Say "  getting Python with winget (this takes a minute)..."
      # | Out-Host everywhere a program runs inside a function: otherwise its text becomes the function's result
      try { & winget @wargs | Out-Host } catch { Say "  winget could not do it: $($_.Exception.Message)" }
      if (Find-Python) { return $true }
      Say "  winget did not leave a working Python. Trying python.org instead."
    }
    $arch = $env:PROCESSOR_ARCHITECTURE
    if ($env:PROCESSOR_ARCHITEW6432) { $arch = $env:PROCESSOR_ARCHITEW6432 }
    $suffix = $null
    if ($arch -eq "AMD64") { $suffix = "amd64" }
    if ($arch -eq "ARM64") { $suffix = "arm64" }
    if (-not $suffix) {
      Say "  x I don't have an installer for this kind of processor ($arch). Get Python from https://www.python.org/downloads/"
      return $false
    }
    $url = "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-$suffix.exe"
    if ($Dry) {
      Say "  would download: $url"
      Say ("  would run: python-$PyVersion-$suffix.exe " + ($iargs -join " "))
      return $false
    }
    $dst = Join-Path $env:TEMP "python-$PyVersion-$suffix.exe"
    try {
      Say "  downloading Python from python.org (about 30 MB)..."
      [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
      Invoke-WebRequest -Uri $url -OutFile $dst -UseBasicParsing
      $sig = Get-AuthenticodeSignature -FilePath $dst
      if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "Python Software Foundation") {
        Say "  x the downloaded installer is not signed by the Python Software Foundation, so I will not run it."
        Remove-Item $dst -Force -ErrorAction SilentlyContinue
        return $false
      }
      Say "  installing Python (a minute, no windows will open)..."
      $p = Start-Process -FilePath $dst -ArgumentList $iargs -Wait -PassThru
      Remove-Item $dst -Force -ErrorAction SilentlyContinue
      if ($p.ExitCode -ne 0) { Say "  x the Python installer stopped with code $($p.ExitCode)."; return $false }
    } catch {
      Say "  x could not get Python: $($_.Exception.Message)"
      return $false
    }
    if (Find-Python) { return $true }
    return $false
  }

  function Get-Source {
    $tag = $env:CHODE_VERSION
    if ($tag) {
      if ($tag -match "^v?\d+\.\d+\.\d+([.\-][A-Za-z0-9.]+)?$") {
        if ($tag -notmatch "^v") { $tag = "v$tag" }
        return "https://github.com/chchchadzilla/chode/archive/refs/tags/$tag.zip"
      }
      Say "  (ignoring CHODE_VERSION='$tag': it does not look like v1.2.3; installing the newest instead)"
    }
    return "https://github.com/chchchadzilla/chode/archive/refs/heads/main.zip"
  }

  function Install-Chode($py, [string]$src) {
    # Returns "pipx", "pip" or $null (failed).
    if (Get-Command pipx -ErrorAction SilentlyContinue) {
      & pipx install --force $src | Out-Host
      if ($LASTEXITCODE -eq 0) { return "pipx" }
      return $null
    }
    $flags = @("--upgrade")
    if (-not $env:VIRTUAL_ENV) {
      # A per-user Python is writable by you: installing into it puts `chode` on the PATH the Python installer set
      # up. Only a Python you cannot write to (installed for all users) needs --user.
      & $py.Exe @($py.Rest) -c "import os, sys, sysconfig; sys.exit(0 if os.access(sysconfig.get_paths()['purelib'], os.W_OK) else 4)" *> $null
      if ($LASTEXITCODE -ne 0) { $flags += "--user" }
    }
    & $py.Exe @($py.Rest) -m pip install @flags $src | Out-Host
    $code = $LASTEXITCODE
    if ($code -ne 0) {
      & $py.Exe @($py.Rest) -m pip --version *> $null
      if ($LASTEXITCODE -ne 0) {
        Say "  this Python has no pip yet; adding it..."
        & $py.Exe @($py.Rest) -m ensurepip --upgrade *> $null
        & $py.Exe @($py.Rest) -m pip install @flags $src | Out-Host
        $code = $LASTEXITCODE
      }
    }
    if ($code -eq 0) { return "pip" }
    return $null
  }

  function Get-PythonPath($py) {
    # Where this Python lives, for the shortcut. Not read off the console: Windows PowerShell 5.1 decodes a
    # program's output with the console's old code page, so a profile folder with an accent in its name
    # (C:\Users\Zoe with two dots on the e) arrives garbled and the shortcut points nowhere. Python writes the
    # path to a UTF-8 file instead, and the file's name travels as an argument, which Windows passes intact.
    $tmp = $null
    try {
      $tmp = [System.IO.Path]::GetTempFileName()
      & $py.Exe @($py.Rest) -c "import sys; open(sys.argv[1], 'w', encoding='utf-8').write(sys.executable)" $tmp *> $null
      if ($LASTEXITCODE -eq 0) {
        $found = [System.IO.File]::ReadAllText($tmp, (New-Object System.Text.UTF8Encoding $false)).Trim()
        if ($found) { return $found }
      }
    } catch { } finally {
      if ($tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
    }
    $cmd = Get-Command $py.Exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { return $cmd.Source }
    return $py.Exe
  }

  function Get-ChodeIcon($py) {
    # The picture for the shortcut ships inside the package (chode.ico). Its path comes back through a UTF-8
    # file, for the reason given in Get-PythonPath. Finding none is never an error: the shortcut then keeps
    # the picture Windows gives it.
    $tmp = $null
    try {
      $tmp = [System.IO.Path]::GetTempFileName()
      & $py.Exe @($py.Rest) -c "import os, sys, chode; p = os.path.join(os.path.dirname(os.path.abspath(chode.__file__)), 'chode.ico'); open(sys.argv[1], 'w', encoding='utf-8').write(p if os.path.isfile(p) else '')" $tmp *> $null
      if ($LASTEXITCODE -eq 0) {
        $found = [System.IO.File]::ReadAllText($tmp, (New-Object System.Text.UTF8Encoding $false)).Trim()
        if ($found) { return $found }
      }
    } catch { } finally {
      if ($tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
    }
    return ""
  }

  function Get-ChodeHome {
    if ($env:CHODE_HOME) { return $env:CHODE_HOME }
    return (Join-Path $HOME ".chode")
  }

  function New-ChodeShortcuts([string]$launch, [string]$pyPath, [string]$how, [string]$icon) {
    # $launch is what the shortcut runs, already quoted, for example: "C:\...\python.exe" -m chode
    # Each part is on its own: a shortcut that cannot be made never fails the install.
    $made = @()
    $proj = $null
    try {
      $docs = [Environment]::GetFolderPath("MyDocuments")
      if (-not $docs) { $docs = $HOME }
      $proj = Join-Path $docs "CHODE"
      if (-not $Dry -and -not (Test-Path $proj)) { New-Item -ItemType Directory -Path $proj -Force | Out-Null }
    } catch { Say "  (could not make the projects folder: $($_.Exception.Message))"; $proj = $HOME }
    $places = @()
    try { $places += [Environment]::GetFolderPath("Desktop") } catch { }
    try { $places += [Environment]::GetFolderPath("Programs") } catch { }
    if ($Dry -and $icon) { Say "  would give the shortcut this picture: $icon" }
    $shell = $null
    if (-not $Dry) {
      try { $shell = New-Object -ComObject WScript.Shell } catch { Say "  (could not make shortcuts on this computer: $($_.Exception.Message))" }
    }
    foreach ($dir in $places) {
      if (-not $dir) { continue }
      $lnk = Join-Path $dir "CHODE.lnk"
      # cmd /k keeps the window open when CHODE ends, so a message is never lost with the window, and leaves you at
      # a prompt in your projects folder where typing chode starts it again.
      $arguments = "/k `"$launch`""
      if ($Dry) { Say "  would make the shortcut: $lnk -> cmd.exe $arguments (starts in $proj)"; $made += $lnk; continue }
      if (-not $shell) { continue }
      try {
        if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        $s = $shell.CreateShortcut($lnk)
        $s.TargetPath = (Join-Path $env:SystemRoot "System32\cmd.exe")
        $s.Arguments = $arguments
        $s.WorkingDirectory = $proj
        $s.Description = "CHODE: say what you want built"
        if ($icon) { try { if (Test-Path -LiteralPath $icon) { $s.IconLocation = "$icon,0" } } catch { } }
        $s.Save()
        $made += $lnk
      } catch { Say "  (could not make the shortcut in $dir : $($_.Exception.Message))" }
    }
    if ($Dry) { return $made }
    try {
      $homeDir = Get-ChodeHome
      if (-not (Test-Path $homeDir)) { New-Item -ItemType Directory -Path $homeDir -Force | Out-Null }
      $rec = @{ shortcuts = @($made); projects_dir = $proj; python = $pyPath; how = $how; installed_at = (Get-Date).ToUniversalTime().ToString("s") + "Z" }
      $json = $rec | ConvertTo-Json -Depth 4
      [System.IO.File]::WriteAllText((Join-Path $homeDir "installed.json"), $json, (New-Object System.Text.UTF8Encoding $false))
    } catch { Say "  (could not write down what was installed: $($_.Exception.Message))" }
    return $made
  }

  # ------------------------------------------------------------------------------------------------------------

  Say ""
  Say "  CHODE - code thicc like a tuna can"
  Say ""

  $py = Find-Python
  if (-not $py) {
    $ok = Install-Python
    if ($ok) { $py = Find-Python }
    if (-not $py) {
      if (-not $Dry) {
        Say ""
        Say "  x Python is still missing, so CHODE was NOT installed. Get it from https://www.python.org/downloads/"
        Say "    (tick 'Add python.exe to PATH'), open a NEW PowerShell window, and run this line again."
      }
      return
    }
    Say "  + Python is ready"
  }

  $src = Get-Source
  $how = Install-Chode $py $src
  if (-not $how) {
    Say ""
    Say "  x the install failed (see the messages above). CHODE was NOT installed."
    return
  }

  $version = ""
  $pyPath = ""
  $launch = ""
  $icon = ""
  if ($how -eq "pip") {
    $line = (& $py.Exe @($py.Rest) -m chode version 2>$null | Select-Object -First 1)
    if ($LASTEXITCODE -ne 0) {
      Say "  x installed, but Python cannot start it. Try:  $($py.Exe) $($py.Rest) -m pip install --upgrade $src"
      return
    }
    if ("$line" -match "(\d+\.\d+\.\d+)") { $version = $Matches[1] }
    $pyPath = Get-PythonPath $py
    $launch = "`"$pyPath`" -m chode"
    if ($OnWindows -or $Dry) { $icon = Get-ChodeIcon $py }
  } else {
    $cmd = Get-Command chode -ErrorAction SilentlyContinue
    if ($cmd) {
      $launch = "`"$($cmd.Source)`""
      $line = (& chode version 2>$null | Select-Object -First 1)
      if ("$line" -match "(\d+\.\d+\.\d+)") { $version = $Matches[1] }
    }
  }

  $made = @()
  if ($env:CHODE_NO_SHORTCUTS -ne "1" -and $launch -and ($OnWindows -or $Dry)) { $made = @(New-ChodeShortcuts $launch $pyPath $how $icon) }

  Say ""
  $label = "CHODE"
  if ($version) { $label = "CHODE $version" }
  Say "  + $label is installed (with $how)."
  $short = [bool](Get-Command chode -ErrorAction SilentlyContinue)
  $typed = "chode"
  if (-not $short -and $how -eq "pip") {
    # the same Python this script just used, by the name a new terminal will know it by
    if ($py.Exe -eq "python" -or $py.Exe -eq "py") { $typed = ((@($py.Exe) + @($py.Rest) + @("-m", "chode")) -join " ") }
    elseif (Get-Command py -ErrorAction SilentlyContinue) { $typed = "py -m chode" }
    else { $typed = "python -m chode" }
  }
  if ($made.Count -gt 0) { Say "    Start it: double-click CHODE on your Desktop. Or type  $typed  in any folder." }
  else { Say "    Start it: type  $typed  in any folder." }
  Say "    The first run needs no setup: press Enter, then say what you want built."
  if (-not $short) { Say "    (the short command  chode  works in a NEW terminal window)" }
  Say ""
}
