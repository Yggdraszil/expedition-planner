# Finds the running planner, checks it with diagnose.py, copies the report and shows the zip with the pictures.
#   irm https://raw.githubusercontent.com/Yggdraszil/expedition-planner/main/tools/diagnose.ps1 | iex
$py = Get-Process python -ErrorAction SilentlyContinue | Where-Object { $_.Path -and (Test-Path -LiteralPath (Join-Path (Split-Path (Split-Path $_.Path)) 'app\live.py')) } | Select-Object -First 1 -ExpandProperty Path
if (-not $py) {
    Write-Host 'The planner is not running. Start it with "Start planner.bat", switch Live on, then run this again.' -ForegroundColor Yellow
} else {
    $dir = Join-Path ([IO.Path]::GetTempPath()) 'planner-check'
    $script = Join-Path ([IO.Path]::GetTempPath()) 'planner-diagnose.py'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/Yggdraszil/expedition-planner/main/tools/diagnose.py' -OutFile $script
    & $py -X utf8 $script
    $report = Join-Path $dir 'report.txt'
    if (Test-Path -LiteralPath $report) {
        Get-Content -LiteralPath $report -Raw -Encoding UTF8 | Set-Clipboard
        Write-Host "`nThe report is copied: paste it with Ctrl+V. Send planner-check.zip too (it has pictures of the game)." -ForegroundColor Green
        $zip = Join-Path $dir 'planner-check.zip'
        if (Test-Path -LiteralPath $zip) { explorer.exe "/select,`"$zip`"" }
    }
}
