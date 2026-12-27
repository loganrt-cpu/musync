# Installs, updates and removes the real installer. Meant for GitHub's build
# machines: it changes the PC it runs on, so it refuses to run anywhere else.
param([switch]$Signed)  # everything of ours has to be signed, see sign.ps1
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true') { throw 'Only for GitHub Actions.' }
$setup = Resolve-Path 'dist\Musync-Setup.exe'
$dir = "$env:LOCALAPPDATA\Programs\Musync"
$exe = "$dir\Musync.exe"
$data = "$env:APPDATA\Musync"
$startMenu = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Musync.lnk"

function Invoke-Program($file, $arguments) {
    $p = Start-Process $file $arguments -PassThru
    if (-not $p.WaitForExit(120000)) { $p.Kill(); throw "$file $arguments never finished" }
    if ($p.ExitCode) { throw "$file $arguments failed ($($p.ExitCode))" }
}
function Assert($what, $ok) { if (-not $ok) { throw "FAILED: $what" }; "ok  $what" }
function Wait-Until($check) {
    foreach ($i in 1..60) { if (& $check) { return $true }; Start-Sleep -Milliseconds 500 }
    $false
}
function Get-App($name = 'Musync') { @(Get-Process $name -ErrorAction SilentlyContinue) }
function Wait-App($count, $name = 'Musync') { Wait-Until { (Get-App $name).Count -eq $count } }

# Finds buttons in the app's window and presses them, like a screen reader does.
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
function Get-Button($text) {
    $element = [System.Windows.Automation.AutomationElement]
    $named = [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, $text)
    foreach ($p in Get-App) {
        $itsOwn = [System.Windows.Automation.PropertyCondition]::new($element::ProcessIdProperty, $p.Id)
        foreach ($window in $element::RootElement.FindAll('Children', $itsOwn)) {
            if ($button = $window.FindFirst('Descendants', $named)) { return $button }
        }
    }
}
function Push-Button($text) {
    if (-not (Wait-Until { Get-Button $text })) { throw "FAILED: there is no $text button" }
    (Get-Button $text).GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}

Invoke-Program $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
Assert 'program installed' (Test-Path $exe)
Assert 'browser extension installed' (Test-Path "$dir\browser_extension\manifest.json")
Assert 'start menu shortcut' (Test-Path $startMenu)
Assert 'knows where updates come from' ((Get-Content "$dir\update_source.txt") -eq $env:GITHUB_REPOSITORY)
Assert 'not opened by a silent install' ((Get-App).Count -eq 0)
if ($Signed) {
    foreach ($file in $setup, $exe, "$dir\unins000.exe") {
        Assert "$(Split-Path $file -Leaf) is signed" ((Get-AuthenticodeSignature $file).Status -eq 'Valid')
    }
}

# A build machine has no controller or music, but every part must load.
$untouched = "$env:APPDATA\RL Music Overlay\config.json"
New-Item -ItemType Directory -Force (Split-Path $untouched) | Out-Null
Set-Content $untouched '{}'
$p = Start-Process $exe "--self-test `"$env:RUNNER_TEMP\self.txt`"" -PassThru -Wait
Get-Content "$env:RUNNER_TEMP\self.txt"
Assert 'installed copy passes its self-test' ($p.ExitCode -eq 0)
Assert 'self-test leaves settings alone' ((Test-Path $untouched) -and -not (Test-Path $data))
Remove-Item (Split-Path $untouched) -Recurse -Force

# Nothing may run until the privacy policy is accepted. If this broke, nobody could
# open the app, and it couldn't update itself either.
$settings = "$data\config.json"
$backup = "$data\config.backup.json"  # written when the app really starts
Start-Process $exe
Push-Button 'Quit'
Assert 'declining the policy quits' (Wait-App 0)
Start-Process $exe '--background'
Assert 'asks again next time' (Wait-Until { Get-Button 'Accept' })
Invoke-Program $exe '--quit'
Assert 'can be closed while it asks' (Wait-App 0)
Assert 'nothing saved so far' (-not (Test-Path $settings) -and -not (Test-Path $backup))
Start-Process $exe '--background'
Push-Button 'Accept'
Assert 'app starts once the policy is accepted' (Wait-Until { Test-Path $backup })
Start-Sleep 4
Assert 'app keeps running' ((Get-App).Count -eq 1)
$old = (Get-App)[0].Id
Set-Content $settings ((Get-Content $settings -Raw) -replace '"scale": 100', '"scale": 123')
Remove-Item $backup
Set-Content "$dir\_internal\left-over.txt" 'x'

# The same way the app updates itself
Invoke-Program $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /REOPEN=background'
Assert 'update reopens the app' (Wait-App 1)
Assert 'update closed the old copy' ((Get-App)[0].Id -ne $old)
Assert 'update removes old files' (-not (Test-Path "$dir\_internal\left-over.txt"))
Assert 'the policy is not asked again' (Wait-Until { Test-Path $backup })
Assert 'update keeps settings' ((Get-Content $settings -Raw) -match '"scale": 123')

Invoke-Program "$dir\unins000.exe" '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
Assert 'uninstall closes the app' (Wait-App 0)
foreach ($i in 1..20) { if (Test-Path $dir) { Start-Sleep -Milliseconds 500 } }
Assert 'uninstall removes the program' (-not (Test-Path $exe))
Assert 'uninstall removes the shortcut' (-not (Test-Path $startMenu))
Assert 'silent uninstall keeps settings' (Test-Path $settings)

# Someone who doesn't want automatic updates. It's only asked if there are no settings yet.
$noUpdates = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS="!updates"'
$before = Get-Content $settings -Raw
Invoke-Program $setup $noUpdates
Assert 'installing again keeps settings' ((Get-Content $settings -Raw) -eq $before)
Remove-Item $settings, $backup
Invoke-Program $setup $noUpdates
Assert 'updates can be turned off while installing' ((Get-Content $settings -Raw | ConvertFrom-Json).auto_update -eq $false)
Invoke-Program "$dir\unins000.exe" '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
Assert 'nothing is left of the program' (Wait-Until { -not (Test-Path $dir) })

# Someone with the last version under the old name, updating from inside the app
Remove-Item $data -Recurse -Force
$oldName = 'RL Music Overlay'
$oldDir = "$env:LOCALAPPDATA\Programs\$oldName"
$oldData = "$env:APPDATA\$oldName"
$oldSetup = "$env:RUNNER_TEMP\old-setup.exe"
$ProgressPreference = 'SilentlyContinue'
Invoke-WebRequest "https://github.com/$env:GITHUB_REPOSITORY/releases/download/v2.1.0/RL-Music-Overlay-Setup.exe" -OutFile $oldSetup
Invoke-Program $oldSetup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /TASKS=desktop,startup'
New-Item -ItemType Directory -Force $oldData | Out-Null
$mine = '{"scale": 123, "position": "bottom_left", "party_name": "Someone", "bindings": {"previous": ["dpad_left", "ls"], "play_pause": ["touchpad"], "next": ["dpad_right", "rs"], "clear": ["ls", "y"]}}'
Set-Content "$oldData\config.json" $mine
Start-Process "$oldDir\$oldName.exe" '--background'
Assert '2.1 starts' (Wait-App 1 $oldName)
Invoke-Program $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /REOPEN=background'
Assert '2.1 was closed' (Wait-App 0 $oldName)
Assert '2.1 updates into the new app' (Wait-App 1)
Assert 'and asks to accept the policy' (Wait-Until { Get-Button 'Accept' })
Assert 'old program is gone' (-not (Test-Path "$oldDir\$oldName.exe"))
Assert 'new program is in place' (Test-Path "$oldDir\Musync.exe")
Assert 'browser extension stays where browsers load it' (Test-Path "$oldDir\browser_extension\manifest.json")
foreach ($place in 'Programs', 'Startup', 'DesktopDirectory') {
    $folder = [Environment]::GetFolderPath($place)
    Assert "$place shortcut renamed" ((Test-Path "$folder\Musync.lnk") -and -not (Test-Path "$folder\$oldName.lnk"))
}
Assert 'settings came along' ((Get-Content $settings -Raw).Trim() -eq $mine)
Push-Button 'Accept'
Assert 'the new version starts' (Wait-Until { Test-Path $backup })
$kept = Get-Content $settings -Raw | ConvertFrom-Json  # as the new version understood them
Assert 'the new version uses them' ($kept.scale -eq 123 -and $kept.party_name -eq 'Someone' -and "$($kept.bindings.previous)" -eq 'dpad_left ls' -and "$($kept.bindings.clear)" -eq 'ls y' -and $kept.overlay_x -eq 0 -and $kept.overlay_y -eq 1)
$entries = @(Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' | Where-Object { $_.DisplayName -in 'Musync', $oldName })
Assert 'listed once in Windows, under the new name' ($entries.Count -eq 1 -and $entries[0].DisplayName -eq 'Musync')
Invoke-Program "$oldDir\unins000.exe" '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
Assert 'and uninstalls' ((Wait-App 0) -and -not (Test-Path "$oldDir\Musync.exe"))
