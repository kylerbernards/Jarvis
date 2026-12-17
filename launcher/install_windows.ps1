# Installs the Ultron launcher (double clap or "Ultron power on") so it runs from when you log in to Windows.
# Run in PowerShell from this folder:  powershell -ExecutionPolicy Bypass -File install_windows.ps1
param([switch]$TokenFromClipboard)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    Write-Host "Python is not installed. Install it from https://www.python.org/downloads/ (tick 'Add to PATH'), then run this again."
    exit 1
}

py -3 -m venv "$here\.venv"
& "$here\.venv\Scripts\python.exe" -m pip install --upgrade pip
& "$here\.venv\Scripts\python.exe" -m pip install -r "$here\requirements.txt"

if (-not (Test-Path "$here\launcher_config.ini")) {
    $server = if ($TokenFromClipboard) { "" } else { Read-Host "Ultron server address [https://jarvis-production-06c32074.up.railway.app]" }
    if (-not $server) { $server = "https://jarvis-production-06c32074.up.railway.app" }
    if ($TokenFromClipboard) { $token = (Get-Clipboard -Raw).Trim() } else { $token = Read-Host "Paste ULTRON_TOKEN (copy it from Railway > Jarvis > Variables)" }
    if ($token.Length -lt 24 -or $token -match "\s") { Write-Host "That doesn't look like the Ultron key. Copy ULTRON_TOKEN from Railway and try again."; exit 1 }
    $cfg = (Get-Content "$here\launcher_config.example.ini" -Raw)
    $cfg = $cfg -replace "server_url = .*", "server_url = $server"
    $cfg = $cfg -replace "token = .*", "token = $token"
    [IO.File]::WriteAllText("$here\launcher_config.ini", $cfg)  # UTF-8 without BOM
    Write-Host "Saved launcher_config.ini."
}

# Start at login, with no console window (pythonw)
$startup = [Environment]::GetFolderPath("Startup")
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut("$startup\Ultron Launcher.lnk")
$lnk.TargetPath = "$here\.venv\Scripts\pythonw.exe"
$lnk.Arguments = "`"$here\ultron_launcher.py`""
$lnk.WorkingDirectory = $here
$lnk.Save()

# Ctrl+Shift+T opens the Atlas fusion ring in Obsidian (its own tiny background helper, see ring_hotkey.py)
$ring = $shell.CreateShortcut("$startup\Ultron Ring Hotkey.lnk")
$ring.TargetPath = "$here\.venv\Scripts\pythonw.exe"
$ring.Arguments = "`"$here\ring_hotkey.py`""
$ring.WorkingDirectory = $here
$ring.Save()
Start-Process -FilePath "$here\.venv\Scripts\pythonw.exe" -ArgumentList "`"$here\ring_hotkey.py`"" -WorkingDirectory $here

Write-Host "Testing: Ultron's interface should open now..."
& "$here\.venv\Scripts\python.exe" "$here\ultron_launcher.py" --test

Start-Process -FilePath "$here\.venv\Scripts\pythonw.exe" -ArgumentList "`"$here\ultron_launcher.py`"" -WorkingDirectory $here
Write-Host "Installed and running. Clap twice, or say 'Ultron power on', to start Ultron. The launcher runs by itself whenever you log in."
