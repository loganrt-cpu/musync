# Installs, updates and removes the real installer. Meant for GitHub's build
# machines: it changes the PC it runs on, so it refuses to run anywhere else.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true') { throw 'Only for GitHub Actions.' }
$setup = Resolve-Path 'dist\RL-Music-Overlay-Setup.exe'
$dir = "$env:LOCALAPPDATA\Programs\RL Music Overlay"
$exe = "$dir\RL Music Overlay.exe"
$data = "$env:APPDATA\RL Music Overlay"
$startMenu = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\RL Music Overlay.lnk"

function Invoke-Program($file, $arguments) {
    $p = Start-Process $file $arguments -PassThru
    if (-not $p.WaitForExit(120000)) { $p.Kill(); throw "$file $arguments never finished" }
    if ($p.ExitCode) { throw "$file $arguments failed ($($p.ExitCode))" }
}
function Assert($what, $ok) { if (-not $ok) { throw "FAILED: $what" }; "ok  $what" }
function Get-App { @(Get-Process 'RL Music Overlay' -ErrorAction SilentlyContinue) }
function Wait-App($count) {
    foreach ($i in 1..60) { if ((Get-App).Count -eq $count) { return $true }; Start-Sleep -Milliseconds 500 }
    $false
}

Invoke-Program $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
Assert 'program installed' (Test-Path $exe)
Assert 'browser extension installed' (Test-Path "$dir\browser_extension\manifest.json")
Assert 'start menu shortcut' (Test-Path $startMenu)
Assert 'knows where updates come from' ((Get-Content "$dir\update_source.txt") -eq $env:GITHUB_REPOSITORY)
Assert 'not opened by a silent install' ((Get-App).Count -eq 0)

# A build machine has no controller or music, but every part must load.
$p = Start-Process $exe "--self-test `"$env:RUNNER_TEMP\self.txt`"" -PassThru -Wait
Get-Content "$env:RUNNER_TEMP\self.txt"
Assert 'installed copy passes its self-test' ($p.ExitCode -eq 0)

Start-Process $exe '--background'
Assert 'app starts' (Wait-App 1)
Start-Sleep 4
Assert 'app keeps running' ((Get-App).Count -eq 1)
$old = (Get-App)[0].Id
New-Item -ItemType Directory -Force $data | Out-Null
Set-Content "$data\config.json" '{"scale": 123}'
Set-Content "$dir\_internal\left-over.txt" 'x'

# The same way the app updates itself
Invoke-Program $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /REOPEN=background'
Assert 'update reopens the app' (Wait-App 1)
Assert 'update closed the old copy' ((Get-App)[0].Id -ne $old)
Assert 'update removes old files' (-not (Test-Path "$dir\_internal\left-over.txt"))
Assert 'update keeps settings' ((Get-Content "$data\config.json" -Raw) -match '123')

Invoke-Program "$dir\unins000.exe" '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
Assert 'uninstall closes the app' (Wait-App 0)
foreach ($i in 1..20) { if (Test-Path $dir) { Start-Sleep -Milliseconds 500 } }
Assert 'uninstall removes the program' (-not (Test-Path $exe))
Assert 'uninstall removes the shortcut' (-not (Test-Path $startMenu))
Assert 'silent uninstall keeps settings' (Test-Path "$data\config.json")
