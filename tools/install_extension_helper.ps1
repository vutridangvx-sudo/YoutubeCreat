# Safe Helper Script to Prepare Unpacked Extension Installation on Chrome & Brave
# Does NOT tamper with Chromium HMAC `Secure Preferences` or kill active browser tabs.

$extDir = "D:\social-video-pipeline\tools\yt_studio_autofill_ext"
if (-not (Test-Path "$extDir\manifest.json")) {
    Write-Error "Missing extension directory: $extDir"
    exit 1
}

# 1. Copy exact unpacked folder path to Windows Clipboard
Set-Clipboard -Value $extDir
Write-Host "[OK] Copied extension path to Clipboard: $extDir" -ForegroundColor Green

# 2. Open File Explorer with `yt_studio_autofill_ext` pre-selected for 1-second Drag & Drop
Start-Process "explorer.exe" -ArgumentList "/select,`"$extDir`""

# 3. Launch Publish Hub Dashboard on both Brave and Chrome if installed
$hubUrl = "http://127.0.0.1:8787"
$chromeExe = "$env:ProgramFiles\Google\Chrome\Application\chrome.exe"
$braveExe  = "$env:ProgramFiles\BraveSoftware\Brave-Browser\Application\brave.exe"

if (Test-Path $braveExe) {
    Start-Process $braveExe -ArgumentList $hubUrl
    Write-Host "[OK] Opened Brave -> Paste 'brave://extensions' in address bar & Drag-Drop folder!" -ForegroundColor Cyan
}
if (Test-Path $chromeExe) {
    Start-Process $chromeExe -ArgumentList $hubUrl
    Write-Host "[OK] Opened Chrome -> Paste 'chrome://extensions' in address bar & Drag-Drop folder!" -ForegroundColor Cyan
}
