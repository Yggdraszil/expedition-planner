# Checks whether a Windows PC is ready for the Expedition planner, BEFORE it is installed.
# It only reads: nothing is installed, changed or uploaded. The report goes to the clipboard and to a text file.
# Leaves out: user name, PC name, game account, chat, pictures.
# Use: start Path of Exile 2, stand in the hideout, paste this line into PowerShell, press Enter:
#   irm https://raw.githubusercontent.com/Yggdraszil/expedition-planner/main/tools/check_pc.ps1 | iex
& {
    $ErrorActionPreference = 'Stop'
    $script:out = New-Object Collections.Generic.List[string]
    $script:bad = New-Object Collections.Generic.List[string]
    function Say($t) { $t = ([string]$t).Replace($HOME, '~'); $script:out.Add($t); Write-Host $t }
    function Bad($t) { $script:bad.Add($t) }
    function Step($name, $code) {
        Say ''; Say "[$name]"
        try { & $code } catch { Say "  could not check: $($_.Exception.Message)" }
    }
    function Reg($path, $name) { (Get-ItemProperty -LiteralPath $path -ErrorAction SilentlyContinue).$name }
    Say 'Expedition planner PC check 1'

    Step 'Windows' {
        $o = Get-CimInstance Win32_OperatingSystem
        Say "  $($o.Caption), build $($o.BuildNumber), $($o.OSArchitecture), PowerShell $($PSVersionTable.PSVersion), $($ExecutionContext.SessionState.LanguageMode)"
        Say "  processor type: $env:PROCESSOR_ARCHITECTURE"
        if (-not [Environment]::Is64BitOperatingSystem) { Bad 'Windows is 32-bit, the planner needs 64-bit.' }
        if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { Bad 'This is an ARM PC, the planner is built for Intel/AMD.' }
        foreach ($f in 'mf.dll', 'mfplat.dll', 'msvcp140.dll', 'vcruntime140.dll') { Say "  ${f}: $(Test-Path -LiteralPath (Join-Path $env:SystemRoot "System32\$f"))" }
        if (-not (Test-Path -LiteralPath (Join-Path $env:SystemRoot 'System32\mfplat.dll'))) { Bad 'Windows media files are missing (an "N" edition?), picture reading may not start.' }
        Say "  special letters in the user folder: $($HOME -match '[^\x00-\x7F]')"
    }

    Step 'Hardware' {
        Say "  CPU: $((Get-CimInstance Win32_Processor | Select-Object -First 1).Name)"
        $o = Get-CimInstance Win32_OperatingSystem
        Say ("  memory: {0:N0} GB, free {1:N0} GB" -f ($o.TotalVisibleMemorySize / 1MB), ($o.FreePhysicalMemory / 1MB))
        Get-CimInstance Win32_VideoController | ForEach-Object { Say "  GPU: $($_.Name), driver $($_.DriverVersion)" }
        Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { Say ("  drive {0} {1:N0} GB free" -f $_.DeviceID, ($_.FreeSpace / 1GB)) }
    }

    Step 'Protection that can block the planner' {
        $s = Reg 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' 'VerifiedAndReputablePolicyState'
        $t = switch ($s) { 0 { 'off' } 1 { 'ON' } 2 { 'evaluating' } default { 'not present' } }
        Say "  Smart App Control: $t"
        if ($s -eq 1) { Bad 'Smart App Control is on and may block the planner. Do not change it, tell us first.' }
        Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct | ForEach-Object { Say "  antivirus: $($_.displayName)" }
    }

    Step 'Game' {
        Add-Type -AssemblyName System.Windows.Forms, System.Drawing
        if (-not ('PlannerCheck.Win' -as [type])) {
            Add-Type -Namespace PlannerCheck -Name Win -MemberDefinition @'
[StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
[StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
[DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
[DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr h, ref POINT p);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
[DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr h);
[DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr c);
'@
        }
        $dpi = [IntPtr]::Zero
        try { $dpi = [PlannerCheck.Win]::SetThreadDpiAwarenessContext([IntPtr](-4)) } catch { }     # real pixels
        try {
            [Windows.Forms.Screen]::AllScreens | ForEach-Object { Say "  monitor: $($_.Bounds.Width)x$($_.Bounds.Height) at $($_.Bounds.X),$($_.Bounds.Y)$(if ($_.Primary) { ' (main)' })" }
            $g = Get-Process 'PathOfExile*' -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne [IntPtr]::Zero } | Select-Object -First 1
            if (-not $g) { Say '  game window: NOT FOUND'; Bad 'Path of Exile 2 was not running. Start it, then run this again.'; return }
            $script:exe = $g.Path
            Say "  running: $($g.ProcessName), $(if ($g.Path) { $g.Path } else { 'path not readable (runs as administrator?)' })"
            $h = $g.MainWindowHandle
            $r = New-Object PlannerCheck.Win+RECT; $p = New-Object PlannerCheck.Win+POINT
            [void][PlannerCheck.Win]::GetClientRect($h, [ref]$r); [void][PlannerCheck.Win]::ClientToScreen($h, [ref]$p)
            $scale = try { "$([math]::Round([PlannerCheck.Win]::GetDpiForWindow($h) / 0.96))%" } catch { 'unknown' }
            Say "  game picture: $($r.R)x$($r.B) at $($p.X),$($p.Y), Windows scaling $scale"
            if ([PlannerCheck.Win]::IsIconic($h)) { Say '  the game is minimized'; Bad 'The game was minimized. Leave it visible and run this again.'; return }
            if ($r.R -ne 2560 -or $r.B -ne 1440) { Bad "The game runs at $($r.R)x$($r.B). Live was only tested at 2560x1440." }
            if ($r.R -lt 200 -or $r.B -lt 200) { return }
            # The same kind of screenshot the planner takes. It is only measured, never saved.
            $b = New-Object Drawing.Bitmap $r.R, $r.B
            $d = [Drawing.Graphics]::FromImage($b)
            try {
                $d.CopyFromScreen($p.X, $p.Y, 0, 0, $b.Size)
                $sum = 0; $n = 0
                for ($x = 5; $x -lt $r.R; $x += [int]($r.R / 40)) { for ($y = 5; $y -lt $r.B; $y += [int]($r.B / 24)) { $c = $b.GetPixel($x, $y); $sum += $c.R + $c.G + $c.B; $n++ } }
                $light = [math]::Round($sum / $n / 3, 1)
                Say "  screenshot test: brightness $light of 255"
                if ($light -lt 0.5) { Bad 'The screenshot is black. Set the game to Windowed Fullscreen.' }
            } finally { $d.Dispose(); $b.Dispose() }
        } finally { if ($dpi -ne [IntPtr]::Zero) { [void][PlannerCheck.Win]::SetThreadDpiAwarenessContext($dpi) } }
    }

    Step 'Game folder and log' {
        $dirs = @()
        if ($script:exe) { $dirs += Split-Path $script:exe }
        $steam = Reg 'HKCU:\Software\Valve\Steam' 'SteamPath'
        if ($steam) {
            $libs = @($steam); $vdf = Join-Path $steam 'steamapps\libraryfolders.vdf'
            if (Test-Path -LiteralPath $vdf) { $libs += [regex]::Matches([IO.File]::ReadAllText($vdf), '"path"\s+"([^"]+)"') | ForEach-Object { $_.Groups[1].Value.Replace('\\', '\') } }
            $dirs += $libs | ForEach-Object { [IO.Path]::Combine($_, 'steamapps\common\Path of Exile 2') }
        }
        $own = Reg 'HKCU:\Software\GrindingGearGames\Path of Exile 2' 'InstallLocation'
        if ($own) { $dirs += $own }
        $dirs = @($dirs | ForEach-Object { $_.Replace('/', '\').TrimEnd('\') } | Where-Object { Test-Path -LiteralPath $_ } | Sort-Object -Unique)
        if (-not $dirs) { Say '  not found' }
        $seen = $false
        foreach ($f in $dirs) {
            Say "  $f"
            foreach ($l in 'LatestClient.txt', 'Client.txt') {
                $i = Get-Item -LiteralPath ([IO.Path]::Combine($f, 'logs', $l)) -ErrorAction SilentlyContinue
                if ($i) {
                    Say ("    {0}: {1:N1} MB, written {2:N0} min ago" -f $l, ($i.Length / 1MB), ((Get-Date) - $i.LastWriteTime).TotalMinutes)
                    if ($l -eq 'LatestClient.txt') { $seen = $true }
                } else { Say "    ${l}: missing" }
            }
        }
        if (-not $seen) { Bad 'The game log (LatestClient.txt) was not found.' }
    }

    Step 'Game settings' {
        $file = @([Environment]::GetFolderPath('MyDocuments'), (Join-Path $HOME 'Documents')) |
            ForEach-Object { [IO.Path]::Combine($_, 'My Games', 'Path of Exile 2', 'poe2_production_Config.ini') } |
            Where-Object { Test-Path -LiteralPath $_ } | Sort-Object { (Get-Item -LiteralPath $_).LastWriteTime } | Select-Object -Last 1
        if (-not $file) { Say '  settings file not found'; Bad 'The settings file of the game was not found.'; return }
        Say "  $file"
        # Only these lines are read out; the login part of the file is never shown.
        $want = '^(resolution_width|resolution_height|renderer_type|fullscreen|maximize_window|borderless_windowed_fullscreen|hdr|scene_brightness|upscale|language|minimap_\w+|show_corner_map|auto_recenter_map|map_overlay_mods_hidden|user_input_mode|gamepad_hud_mode|popup_size_scale)=(.*)$'
        $v = @{}
        foreach ($x in [IO.File]::ReadAllLines($file)) { if ($x.Trim() -match $want) { $v[$Matches[1]] = $Matches[2]; Say "  $($x.Trim())" } }
        if ($v['fullscreen'] -eq 'true') { Bad 'The game is in Fullscreen. Set it to Windowed Fullscreen.' }
        if ($v['hdr'] -eq 'true') { Bad 'HDR is on in the game, the colours may be read wrong.' }
        if ($v['minimap_walkability_alpha'] -and $v['minimap_walkability_alpha'] -ne '1') { Bad 'Map Transparency in the game is not 100%.' }
        if ($v['map_overlay_mods_hidden'] -eq 'true') { Bad 'The modifier list beside the overlay map is hidden, the planner reads it.' }
        if ($v['language'] -and $v['language'] -notmatch '^en') { Bad "The game language is '$($v['language'])', the planner reads English only." }
    }

    Step 'Planner' {
        $c = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
        Say "  port 8765: $(if ($c) { 'used by ' + (Get-Process -Id $c[0].OwningProcess).ProcessName } else { 'free' })"
        Say "  browser: $(Reg 'HKCU:\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice' 'ProgId')"
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        foreach ($u in 'https://github.com/Yggdraszil/expedition-planner/releases/latest', 'https://poe.ninja/') {
            try { $a = Invoke-WebRequest -UseBasicParsing -Uri $u -TimeoutSec 15; Say "  $u answers ($($a.StatusCode))" }
            catch { if ($_.Exception.Response) { Say "  $u can be reached ($([int]$_.Exception.Response.StatusCode))"; continue }; Say "  $u : $($_.Exception.Message)"; if ($u -match 'github') { Bad 'GitHub cannot be reached, the download comes from there.' } }
        }
    }

    Say ''; Say '[Result]'
    if ($script:bad.Count) { $script:bad | ForEach-Object { Say "  LOOK AT: $_" } } else { Say '  No problems found.' }
    $file = Join-Path ([IO.Path]::GetTempPath()) 'planner-pc-check.txt'
    $text = $script:out -join "`r`n"
    try { [IO.File]::WriteAllText($file, $text); Write-Host "`nSaved as $file" } catch { }
    try { Set-Clipboard -Value $text; Write-Host 'The report is copied: paste it to your friend with Ctrl+V.' -ForegroundColor Green }
    catch { Write-Host 'Copying did not work: select the text above and copy it.' -ForegroundColor Yellow }
}
