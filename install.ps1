# CHODE one-line installer (Windows PowerShell 5.1+):
#   irm https://raw.githubusercontent.com/chchchadzilla/chode/main/install.ps1 | iex
# Needs Python 3.9+. Does NOT need git: it installs from GitHub's zip of main.
$src = "https://github.com/chchchadzilla/chode/archive/refs/heads/main.zip"
Write-Host ""
Write-Host "  CHODE - code thicc like a tuna can"
Write-Host ""

# Find a Python that really runs. `python` first (an active venv wins); the Microsoft Store stub named
# python.exe exists on machines WITHOUT Python and fails here, so we fall through to the py launcher.
$pyExe = $null; $pyArgs = @()
foreach ($cand in @(@("python"), @("py", "-3"))) {
  $exe = $cand[0]
  if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
  $rest = @(); if ($cand.Length -gt 1) { $rest = @($cand[1]) }
  try { & $exe @rest --version *> $null } catch { continue }
  if ($LASTEXITCODE -eq 0) { $pyExe = $exe; $pyArgs = $rest; break }
}
if (-not $pyExe) {
  Write-Host "  x Python 3.9+ not found. Install it from https://www.python.org/downloads/ and tick 'Add python.exe to PATH',"
  Write-Host "    then open a NEW PowerShell window and run this again."
  return
}

if (Get-Command pipx -ErrorAction SilentlyContinue) {
  pipx install --force $src
  $how = "pipx"
} else {
  $userFlag = @("--user"); if ($env:VIRTUAL_ENV) { $userFlag = @() }   # pip refuses --user inside a venv
  & $pyExe @pyArgs -m pip install @userFlag --upgrade $src
  $how = "pip"
}
if ($LASTEXITCODE -ne 0) {
  Write-Host ""
  Write-Host "  x the install failed (see the messages above). Nothing was installed."
  return
}

& $pyExe @pyArgs -m chode version *> $null
if ($LASTEXITCODE -ne 0 -and $how -eq "pip") {
  Write-Host "  x installed, but Python can't import it. Try:  $pyExe $pyArgs -m pip install --upgrade $src"
  return
}
Write-Host "  + installed with $how"
Write-Host ""
$run = "chode"
if (-not (Get-Command chode -ErrorAction SilentlyContinue)) { $run = (@($pyExe) + $pyArgs + @("-m", "chode")) -join " " }
Write-Host "  next:  $run setup      <- 60 seconds, no coding required"
Write-Host "         $run import     <- pull your gear from Claude Code / Cursor / Codex / VS Code"
if ($run -ne "chode") { Write-Host "  (a NEW terminal window may be needed before the short 'chode' command works)" }
Write-Host ""
