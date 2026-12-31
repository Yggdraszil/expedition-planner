# Installs the expedition planner for Path of Exile 2: downloads the newest version, unpacks it into
# %LOCALAPPDATA%\Expedition planner, puts a shortcut on the desktop and starts it. No administrator rights needed.
#   irm https://raw.githubusercontent.com/Yggdraszil/expedition-planner/main/tools/install.ps1 | iex
# To remove it: close the planner, then delete that folder and the shortcut.
& {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'      # the progress bar makes downloads many times slower
    $base = [Environment]::GetFolderPath('LocalApplicationData')
    $dir = Join-Path $base 'Expedition planner'
    $bat = Join-Path $dir 'Start planner.bat'
    $temp = Join-Path $base ('expedition-planner-' + [Guid]::NewGuid().ToString('N'))
    try {
        if (Test-Path -LiteralPath $bat) {
            Write-Host 'The planner is installed already; it offers new versions by itself.' -ForegroundColor Green
        } elseif (Test-Path -LiteralPath $dir) {
            Write-Host "There is a folder without a working planner in it: $dir" -ForegroundColor Yellow
            Write-Host 'Rename or delete it, then run this again. Nothing was changed.' -ForegroundColor Yellow; return
        } else {
            [void](New-Item -ItemType Directory -Path $temp)
            $zip = Join-Path $temp 'planner.zip'
            Write-Host 'Downloading the planner (about 115 MB)...'
            Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/Yggdraszil/expedition-planner/releases/latest/download/Expedition-planner.zip' -OutFile $zip
            Write-Host 'Unpacking...'
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            [IO.Compression.ZipFile]::ExtractToDirectory($zip, $temp)
            $new = Join-Path $temp 'Expedition planner'
            if (-not (Test-Path -LiteralPath (Join-Path $new 'Start planner.bat'))) { throw 'the download is not complete' }
            Move-Item -LiteralPath $new -Destination $dir
            Write-Host "Installed in $dir" -ForegroundColor Green
        }
        try {
            $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Expedition planner.lnk'))
            $link.TargetPath = $bat
            $link.WorkingDirectory = $dir
            $link.Save()
            Write-Host 'From now on, start it with "Expedition planner" on the desktop.'
        } catch { Write-Host "No desktop shortcut could be made. Start it with: $bat" -ForegroundColor Yellow }
        Start-Process -FilePath $bat -WorkingDirectory $dir
    } catch {
        Write-Host "It did not work: $($_.Exception.Message)" -ForegroundColor Red
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue }
    }
}
