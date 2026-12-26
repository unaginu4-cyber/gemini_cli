[CmdletBinding()]
param(
    [string]$InputPath = "",
    [string]$OutDir = "",
    [string]$Command = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$CliDir = Join-Path $env:USERPROFILE "gemini_cli"
if (-not $OutDir) { $OutDir = Join-Path $CliDir "error_exports" }
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$txtOut = Join-Path $OutDir "red_errors_${stamp}.txt"
$jsonlOut = Join-Path $OutDir "red_errors_${stamp}.jsonl"

$pattern = '(?i)(ParserError|SyntaxError|MethodInvocationException|CommandNotFoundException|UnauthorizedAccessException|Error:\s|Exception:|HTTP\s+[45]\d\d|unknown url type:|is not recognized|用語\s+''.+''\s+は.*認識されません|単項演算子)'

$records = New-Object System.Collections.Generic.List[object]

function Add-MatchedLines([string[]]$Lines, [string]$SourceName) {
    for ($i = 0; $i -lt $Lines.Count; $i++) {
        $line = $Lines[$i]
        if ([string]::IsNullOrWhiteSpace($line)) { continue }
        if ($line -match $pattern) {
            $records.Add([pscustomobject]@{
                timestamp = (Get-Date).ToString("o")
                source    = $SourceName
                line_no   = ($i + 1)
                text      = $line
            })
        }
    }
}

if ($Command) {
    $tmpLog = Join-Path $OutDir "cmd_capture_${stamp}.log"
    $null = Start-Transcript -Path $tmpLog -Force
    try {
        Invoke-Expression $Command
    } catch {
        $records.Add([pscustomobject]@{
            timestamp = (Get-Date).ToString("o")
            source    = "exception"
            line_no   = 0
            text      = $_.Exception.Message
        })
    } finally {
        Stop-Transcript | Out-Null
    }
    $cmdLines = Get-Content -LiteralPath $tmpLog -Encoding UTF8 -ErrorAction SilentlyContinue
    if ($cmdLines) { Add-MatchedLines -Lines $cmdLines -SourceName $tmpLog }
}

if ($InputPath) {
    if (-not (Test-Path -LiteralPath $InputPath)) {
        throw "InputPath が見つかりません: $InputPath"
    }
    $inLines = Get-Content -LiteralPath $InputPath -Encoding UTF8 -ErrorAction SilentlyContinue
    if ($inLines) { Add-MatchedLines -Lines $inLines -SourceName $InputPath }
}

if (-not $Command -and -not $InputPath) {
    $latestTranscript = Get-ChildItem -LiteralPath $OutDir -Filter "cmd_capture_*.log" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($latestTranscript) {
        $inLines = Get-Content -LiteralPath $latestTranscript.FullName -Encoding UTF8 -ErrorAction SilentlyContinue
        if ($inLines) { Add-MatchedLines -Lines $inLines -SourceName $latestTranscript.FullName }
    }
}

$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
$txtLines = @($records | ForEach-Object { "[{0}] ({1}:{2}) {3}" -f $_.timestamp, $_.source, $_.line_no, $_.text })
[System.IO.File]::WriteAllText($txtOut, ($txtLines -join "`r`n") + $(if ($txtLines.Count -gt 0) { "`r`n" } else { "" }), $utf8NoBom)

$jsonlLines = @($records | ForEach-Object { $_ | ConvertTo-Json -Compress })
[System.IO.File]::WriteAllText($jsonlOut, ($jsonlLines -join "`n") + $(if ($jsonlLines.Count -gt 0) { "`n" } else { "" }), $utf8NoBom)

Write-Host "抽出件数: $($records.Count)"
Write-Host "TXT  : $txtOut"
Write-Host "JSONL: $jsonlOut"