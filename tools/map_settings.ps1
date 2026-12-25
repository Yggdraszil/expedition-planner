# Sets PoE2's overlay map the way Live reads it: Map Zoom 100%, Map Transparency 100%, Landscape Transparency 0%.
# Close the game first: it writes its settings file again when it closes. The old file is kept beside it.
#   irm https://raw.githubusercontent.com/Yggdraszil/expedition-planner/main/tools/map_settings.ps1 | iex
& {
    $want = [ordered]@{ minimap_zoom = '1'; minimap_walkability_alpha = '1'; minimap_geometry_alpha = '0' }
    # Documents can be moved to OneDrive: take the settings file that was written last.
    $file = @([Environment]::GetFolderPath('MyDocuments'), (Join-Path $HOME 'Documents')) |
        ForEach-Object { [IO.Path]::Combine($_, 'My Games', 'Path of Exile 2', 'poe2_production_Config.ini') } |
        Where-Object { Test-Path -LiteralPath $_ } | Sort-Object { (Get-Item -LiteralPath $_).LastWriteTime } | Select-Object -Last 1
    if (Get-Process 'PathOfExile*' -ErrorAction SilentlyContinue) {
        Write-Host 'Path of Exile 2 is running. Close it completely, then run this again. Nothing was changed.' -ForegroundColor Yellow; return
    }
    if (-not $file) {
        Write-Host 'The settings file of Path of Exile 2 was not found in Documents. Nothing was changed.' -ForegroundColor Red; return
    }
    try {
        # Latin-1 keeps every byte as it is, so nothing else in the file can change.
        $enc = [Text.Encoding]::GetEncoding(28591)
        $old = $enc.GetString([IO.File]::ReadAllBytes($file))
        $new = $old
        foreach ($k in $want.Keys) {
            $found = [regex]::Matches($new, "(?m)^$k=([^\r\n]*)")
            if ($found.Count -ne 1) { Write-Host "'$k' is in the settings file $($found.Count) times instead of once. Nothing was changed." -ForegroundColor Red; return }
            Write-Host ("  {0}: {1} -> {2}" -f $k, $found[0].Groups[1].Value, $want[$k])
            $new = [regex]::Replace($new, "(?m)^$k=[^\r\n]*", "$k=$($want[$k])")
        }
        if ($new -ceq $old) { Write-Host 'Everything is set already, nothing to change.' -ForegroundColor Green; return }
        $backup = "$file.before-planner"
        if (-not (Test-Path -LiteralPath $backup)) { [IO.File]::Copy($file, $backup) }      # keep the first original
        [IO.File]::WriteAllBytes($file, $enc.GetBytes($new))
        if ($enc.GetString([IO.File]::ReadAllBytes($file)) -cne $new) { throw 'the file did not take the changes' }
        Write-Host 'Done. Start the game and open the overlay map with Live on.' -ForegroundColor Green
        Write-Host "Your old settings are kept in: $backup"
    } catch { Write-Host "It did not work: $($_.Exception.Message)" -ForegroundColor Red }
}
