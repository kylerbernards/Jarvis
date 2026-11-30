# Installs the Ultron clap launcher so it starts when you log in to Windows.
# Run in PowerShell from this folder:  powershell -ExecutionPolicy Bypass -File install_windows.ps1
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
    Copy-Item "$here\launcher_config.example.ini" "$here\launcher_config.ini"
    Write-Host "Created launcher_config.ini. Open it and fill in server_url and token."
}

# Start at login, with no console window (pythonw)
$startup = [Environment]::GetFolderPath("Startup")
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut("$startup\Ultron Launcher.lnk")
$lnk.TargetPath = "$here\.venv\Scripts\pythonw.exe"
$lnk.Arguments = "`"$here\ultron_launcher.py`""
$lnk.WorkingDirectory = $here
$lnk.Save()

Write-Host "Installed. Ultron will listen for a double clap after you next log in."
Write-Host "To start it now: double-click 'Ultron Launcher' in $startup"
