# SPIDY Voice — Launch Session (Windows)

# Load config
$configPath = Join-Path $PSScriptRoot "..\config.json"
$config = @{}
if (Test-Path $configPath) {
    $config = Get-Content $configPath | ConvertFrom-Json
}

$WORKSPACE_PATH = $config.workspace_path
if (-not $WORKSPACE_PATH -or -not (Test-Path $WORKSPACE_PATH)) {
    $WORKSPACE_PATH = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
}

$PORT = 8340
if ($config.port) {
    $PORT = $config.port
}

$SPOTIFY_URI = $config.spotify_track
$BROWSER_URL = $config.browser_url

# Load Win32 assemblies for optional window snapping
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class WinPos {
    [DllImport("user32.dll")]
    public static extern bool MoveWindow(IntPtr hWnd, int X, int Y, int W, int H, bool repaint);
    [DllImport("user32.dll")]
    public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
}
"@

function Snap-Window($proc, $x, $y, $w, $h) {
    if ($proc -and $proc.MainWindowHandle -ne 0) {
        [WinPos]::ShowWindow($proc.MainWindowHandle, 9) | Out-Null
        Start-Sleep -Milliseconds 200
        [WinPos]::MoveWindow($proc.MainWindowHandle, $x, $y, $w, $h, $true) | Out-Null
    }
}

$screenW = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea.Width
$screenH = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea.Height
$halfW = [math]::Floor($screenW / 2)
$halfH = [math]::Floor($screenH / 2)

# 1. Start SPIDY Voice server using local virtual environment if present
$pythonExe = Join-Path $WORKSPACE_PATH ".venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    $pythonExe = "python"
}

Start-Process "powershell.exe" -ArgumentList "-NoExit", "-Command", "& `"$pythonExe`" `"$WORKSPACE_PATH\server.py`"" -WindowStyle Normal

# Optional integrations: launch only if configured
if ($SPOTIFY_URI -and $SPOTIFY_URI.Trim()) {
    Start-Process $SPOTIFY_URI -ErrorAction SilentlyContinue
}

if ($config.apps) {
    foreach ($app in $config.apps) {
        if ($app -and $app.Trim()) {
            Start-Process $app -ErrorAction SilentlyContinue
        }
    }
}

# 2. Chrome with SPIDY Voice UI
$chromeUrl = "http://localhost:$PORT"
if ($BROWSER_URL -and $BROWSER_URL.Trim()) {
    $chromeUrl = "$chromeUrl $BROWSER_URL"
}
Start-Process "chrome" -ArgumentList "--autoplay-policy=no-user-gesture-required $chromeUrl" -ErrorAction SilentlyContinue

# 3. Snap windows into quadrants if running
Start-Sleep -Seconds 3

$chrome = Get-Process -Name "chrome" -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
if ($chrome) { Snap-Window $chrome 0 0 $halfW $screenH }

if ($SPOTIFY_URI -and $SPOTIFY_URI.Trim()) {
    $spotify = Get-Process -Name "Spotify" -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
    if ($spotify) { Snap-Window $spotify $halfW $halfH $halfW $halfH }
}
