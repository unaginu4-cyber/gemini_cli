[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Name,
    [string]$FromClipboard = "",
    [string]$Template = "python",
    [string]$Alias = "",
    [switch]$Compile,
    [switch]$Commit,
    [string]$Note = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$BaseDir = Join-Path $env:USERPROFILE "gemini_cli"
New-Item -ItemType Directory -Path $BaseDir -Force | Out-Null

$SafeName = [IO.Path]::GetFileName($Name)
$Target = Join-Path $BaseDir $SafeName
$RegFile = Join-Path $BaseDir "programs_registry.jsonl"
$HistDir = Join-Path $BaseDir "history_backups"
New-Item -ItemType Directory -Path $HistDir -Force | Out-Null

if (Test-Path -LiteralPath $Target) {
    $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
    Copy-Item -LiteralPath $Target -Destination (Join-Path $HistDir "${SafeName}_${stamp}.bak") -Force
}

if ($FromClipboard -eq "true" -or $FromClipboard -eq "1") {
    $Content = Get-Clipboard -Raw
    if (-not $Content) { throw "クリップボードが空です。" }
} elseif ($Template -eq "ps1") {
    $Content = @"
#!/usr/bin/env pwsh
Set-StrictMode -Version Latest
Write-Host "[$SafeName] ready"
"@
} else {
    $Content = @"
#!/usr/bin/env python3
"""Registered program: $SafeName"""

def main() -> int:
    print("[$SafeName] ready")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
"@
}

$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[System.IO.File]::WriteAllText($Target, $Content, $utf8NoBom)

if ($Compile -and $SafeName.EndsWith(".py")) {
    python -m py_compile $Target
}

if ($Alias) {
    $runner = if ($SafeName.EndsWith(".ps1")) { "& `"$Target`"" } else { "python `"$Target`"" }
    $funcLine = "`nfunction $Alias { Set-Location `"$BaseDir`"; $runner @args }"
    if (-not (Test-Path -LiteralPath $PROFILE)) {
        New-Item -ItemType File -Path $PROFILE -Force | Out-Null
    }
    Add-Content -LiteralPath $PROFILE -Value $funcLine
    Write-Host "エイリアス登録: $Alias -> $SafeName (再読込: . `$PROFILE)"
}

$entry = [ordered]@{
    timestamp  = (Get-Date).ToString("o")
    name       = $SafeName
    path       = $Target
    bytes      = (Get-Item -LiteralPath $Target).Length
    alias      = $Alias
    note       = $Note
}
Add-Content -LiteralPath $RegFile -Value ($entry | ConvertTo-Json -Compress) -Encoding utf8NoBom

if ($Commit) {
    Push-Location $BaseDir
    try {
        git add $SafeName "programs_registry.jsonl"
        $msg = if ($Note) { "feat(register): $SafeName - $Note" } else { "feat(register): add $SafeName" }
        git commit -m $msg
    } finally {
        Pop-Location
    }
}

Write-Host "登録作成完了: $Target"
Write-Host "台帳記録    : $RegFile"