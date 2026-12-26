[CmdletBinding()]
param(
    [ValidateSet("update", "list", "rollback")]
    [string]$Mode = "update",
    [string]$SourceFile = "",
    [string]$Note = "",
    [string]$Version = "",
    [switch]$FromClipboard,
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$CliDir = Join-Path $env:USERPROFILE "gemini_cli"
$TargetFile = Join-Path $CliDir "gemini_shell.py"
$HistDir = Join-Path $CliDir "history_backups"
$LedgerPath = Join-Path $HistDir "history.jsonl"

New-Item -ItemType Directory -Path $HistDir -Force | Out-Null

function Get-Sha256Hex([string]$Text) {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($Text)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hash = $sha.ComputeHash($bytes)
        return ([System.BitConverter]::ToString($hash) -replace "-", "").ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Append-Ledger([hashtable]$Entry) {
    $json = ($Entry | ConvertTo-Json -Compress) + "`n"
    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    $fs = [System.IO.File]::Open($LedgerPath, [System.IO.FileMode]::Append, [System.IO.FileAccess]::Write, [System.IO.FileShare]::Read)
    try {
        $bytes = $utf8NoBom.GetBytes($json)
        $fs.Write($bytes, 0, $bytes.Length)
    } finally {
        $fs.Dispose()
    }
}

function Test-PythonLooksValid([string]$Code) {
    if ([string]::IsNullOrWhiteSpace($Code)) { return $false }
    $firstLine = ($Code -split "`r?`n")[0].Trim()
    if ($firstLine -match '^\$(CliDir|FilePath|Code|Text)\b' -or $firstLine -match '^(Set-Location|New-Item|Copy-Item)\b') {
        return $false
    }
    if ($Code -match '(?m)^API_BASE\s*=\s*"?\[https?://') {
        return $false
    }
    return $true
}

function Invoke-PyCompile([string]$Path) {
    $py = Get-Command python -ErrorAction SilentlyContinue
    if (-not $py) { return $true }
    & $py.Source -m py_compile $Path
    return ($LASTEXITCODE -eq 0)
}

if ($Mode -eq "list") {
    if (-not (Test-Path -LiteralPath $LedgerPath)) {
        Write-Host "履歴はまだありません。"
        exit 0
    }
    Get-Content -LiteralPath $LedgerPath -Encoding UTF8 | ForEach-Object {
        $obj = $_ | ConvertFrom-Json
        "{0} | {1} | {2}B | {3} | {4}" -f $obj.timestamp, $obj.action, $obj.bytes, $obj.sha256.Substring(0, 12), $obj.note
    }
    exit 0
}

if ($Mode -eq "rollback") {
    $bakFiles = Get-ChildItem -LiteralPath $HistDir -Filter "gemini_shell_*.py" | Sort-Object Name -Descending
    if (-not $bakFiles) {
        throw "復元可能なバックアップが見つかりません: $HistDir"
    }
    $chosen = if ($Version) {
        $bakFiles | Where-Object { $_.Name -like "*$Version*" } | Select-Object -First 1
    } else {
        $bakFiles | Select-Object -First 1
    }
    if (-not $chosen) {
        throw "指定バージョンに一致するバックアップがありません: $Version"
    }

    $content = [System.IO.File]::ReadAllText($chosen.FullName)
    [System.IO.File]::WriteAllText($TargetFile, $content, [System.Text.UTF8Encoding]::new($false))
    Append-Ledger @{
        timestamp = (Get-Date).ToString("o")
        action    = "rollback"
        backup    = $chosen.Name
        bytes     = ([System.Text.Encoding]::UTF8.GetByteCount($content))
        sha256    = (Get-Sha256Hex $content)
        note      = if ($Note) { $Note } else { "rollback from $($chosen.Name)" }
    }
    Write-Host "復元完了: $($chosen.Name) -> $TargetFile"
    exit 0
}

# Mode == "update"
$newCode = ""
if ($SourceFile) {
    if (-not (Test-Path -LiteralPath $SourceFile)) {
        throw "SourceFile が見つかりません: $SourceFile"
    }
    $newCode = [System.IO.File]::ReadAllText($SourceFile)
} elseif ($FromClipboard) {
    $newCode = Get-Clipboard -Raw
} else {
    throw "更新元を指定してください（-FromClipboard または -SourceFile <path>）。"
}

if (-not $Force -and -not (Test-PythonLooksValid $newCode)) {
    throw "PowerShell行またはリンク混入の疑いがあるため中止しました。必要なら -Force を付けてください。"
}

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$backupName = "gemini_shell_${stamp}.py"
$backupPath = Join-Path $HistDir $backupName
$prevCode = ""

if (Test-Path -LiteralPath $TargetFile) {
    $prevCode = [System.IO.File]::ReadAllText($TargetFile)
    [System.IO.File]::WriteAllText($backupPath, $prevCode, [System.Text.UTF8Encoding]::new($false))
}

[System.IO.File]::WriteAllText($TargetFile, $newCode, [System.Text.UTF8Encoding]::new($false))

if (-not (Invoke-PyCompile $TargetFile)) {
    if ($prevCode) {
        [System.IO.File]::WriteAllText($TargetFile, $prevCode, [System.Text.UTF8Encoding]::new($false))
        Append-Ledger @{
            timestamp = (Get-Date).ToString("o")
            action    = "update_failed_rolled_back"
            backup    = $backupName
            bytes     = ([System.Text.Encoding]::UTF8.GetByteCount($prevCode))
            sha256    = (Get-Sha256Hex $prevCode)
            note      = "py_compile failed; restored previous version"
        }
    }
    throw "py_compile に失敗したため、更新前の状態へ自動復元しました。"
}

Append-Ledger @{
    timestamp = (Get-Date).ToString("o")
    action    = "update"
    backup    = $backupName
    bytes     = ([System.Text.Encoding]::UTF8.GetByteCount($newCode))
    sha256    = (Get-Sha256Hex $newCode)
    note      = if ($Note) { $Note } else { "updated gemini_shell.py" }
}

Write-Host "更新完了: $TargetFile (backup: $backupName)"