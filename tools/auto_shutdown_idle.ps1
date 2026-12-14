param(
    [int]$IdleMinutes = 15,
    [int]$PollSeconds = 30,
    [string]$LsAddress = "",
    [string]$CsrfToken = "",
    [string]$IgnoreConversationId = "",
    [string]$LogPath = "d:\social-video-pipeline\logs\auto_shutdown_idle.log",
    [string]$PidPath = "d:\social-video-pipeline\logs\auto_shutdown_idle.pid",
    [switch]$DryRun
)

$ErrorActionPreference = "SilentlyContinue"

$logDir = Split-Path -Parent $LogPath
if ($logDir -and -not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

# Stop any previous watcher instance
if (Test-Path $PidPath) {
    $oldPidText = (Get-Content -Path $PidPath -Raw).Trim()
    if ($oldPidText -match '^\d+$') {
        $oldPid = [int]$oldPidText
        if ($oldPid -ne $PID) {
            $oldProc = Get-Process -Id $oldPid -ErrorAction SilentlyContinue
            if ($oldProc) {
                Stop-Process -Id $oldPid -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

Set-Content -Path $PidPath -Value $PID -Encoding ASCII

function Write-Log {
    param([string]$Message)
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] $Message"
    Add-Content -Path $LogPath -Value $line -Encoding UTF8
}

function Get-ActiveTasks {
    $active = New-Object System.Collections.Generic.List[string]

    # 1. Check active local Antigravity conversations (excluding self)
    if ($LsAddress -and $CsrfToken) {
        try {
            $headers = @{
                "Content-Type"            = "application/json"
                "Connect-Protocol-Version" = "1"
                "x-antigravity-csrf-token" = $CsrfToken
            }
            $res = Invoke-RestMethod -Method Post `
                -Uri "http://$LsAddress/product.v1.ConversationService/ListConversations" `
                -Headers $headers `
                -Body '{"pageSize": 50, "includeArchived": false}' `
                -TimeoutSec 5
            if ($res -and $res.conversations) {
                foreach ($c in $res.conversations) {
                    if ($c.id -eq $IgnoreConversationId) { continue }
                    $rs = $c.state.runState
                    if ($rs -eq "RUN_STATE_RUNNING" -or $rs -eq "RUN_STATE_CANCELLING") {
                        $title = $c.annotations.title
                        if (-not $title) { $title = $c.state.summary }
                        if (-not $title) { $title = $c.id }
                        $active.Add("AGY:$($c.id) ($title)")
                    }
                }
            }
        } catch {
            # Language server may be closed or unreachable; continue with OS process checks
        }
    }

    # 2. Check active pipeline / render / download / upload processes
    $procs = Get-CimInstance Win32_Process -Filter "Name LIKE '%python%' OR Name LIKE '%ffmpeg%' OR Name LIKE '%ffprobe%' OR Name LIKE '%yt-dlp%' OR Name LIKE '%node%' OR Name LIKE '%realesrgan%'"
    $workPattern = "social-video-pipeline|studio_pipeline|shot_asset_hunter|youtube_publisher|video_builder|editorial_graphics|doc_renderer|map_animator|niche_arbitrage|channel_skill_extractor|studio_cdp_uploader|research_intel|remotion|vndub|render"
    $ignorePattern = "mcp_server\.py|colab-mcp|language_server"

    foreach ($p in $procs) {
        if ($p.ProcessId -eq $PID) { continue }
        $name = $p.Name
        $cmd = if ($p.CommandLine) { $p.CommandLine } else { "" }

        if ($name -match '^(ffmpeg|ffprobe|yt-dlp|realesrgan)') {
            $active.Add("PROC:$name#$($p.ProcessId)")
            continue
        }

        if ($cmd -match $ignorePattern) { continue }

        if ($cmd -match $workPattern) {
            $shortCmd = if ($cmd.Length -gt 90) { $cmd.Substring(0, 90) + "..." } else { $cmd }
            $active.Add("PROC:$name#$($p.ProcessId) [$shortCmd]")
        }
    }

    return $active
}

$idleSecondsRequired = [Math]::Max(60, $IdleMinutes * 60)
$warningSeconds = 60
$preWarningSeconds = [Math]::Max(0, $idleSecondsRequired - $warningSeconds)

Write-Log "STARTED watcher PID=$PID | IdleMinutes=$IdleMinutes | PollSeconds=$PollSeconds | DryRun=$DryRun | IgnoreConv=$IgnoreConversationId"

$idleStart = $null
$shutdownScheduled = $false
$lastSummary = ""

while ($true) {
    $tasks = Get-ActiveTasks
    $now = Get-Date

    if ($tasks.Count -gt 0) {
        if ($shutdownScheduled) {
            Write-Log "NEW TASK DETECTED during shutdown countdown -> cancelling shutdown (shutdown /a)"
            if (-not $DryRun) {
                & shutdown.exe /a 2>$null
            }
            $shutdownScheduled = $false
        }
        $idleStart = $null
        $summary = "ACTIVE ($($tasks.Count)): " + (($tasks | Select-Object -First 4) -join " | ")
        if ($summary -ne $lastSummary) {
            Write-Log $summary
            $lastSummary = $summary
        }
    } else {
        if ($null -eq $idleStart) {
            $idleStart = $now
            Write-Log "IDLE STARTED: Khong con tac vu nao chay. Dem nguoc $IdleMinutes phut..."
            $lastSummary = "IDLE"
        }

        $elapsed = ($now - $idleStart).TotalSeconds

        if (-not $shutdownScheduled -and $elapsed -ge $preWarningSeconds) {
            $msg = "Khong con tac vu nao chay trong $IdleMinutes phut. May tinh se tu dong tat sau $warningSeconds giay. Chay 'shutdown /a' de huy."
            Write-Log "TRIGGERING SHUTDOWN in ${warningSeconds}s (elapsed=$([int]$elapsed)s)"
            if (-not $DryRun) {
                & shutdown.exe /s /t $warningSeconds /c $msg
            } else {
                Write-Log "[DRY-RUN] Would run: shutdown.exe /s /t $warningSeconds /c `"$msg`""
            }
            $shutdownScheduled = $true
        } elseif ($shutdownScheduled -and $elapsed -ge ($idleSecondsRequired + 15)) {
            Write-Log "Shutdown window completed. Exiting watcher."
            break
        }
    }

    Start-Sleep -Seconds $PollSeconds
}
