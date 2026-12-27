# Builds dist\Musync-Setup.exe. Needs Inno Setup 6 (jrsoftware.org).
# -AppOnly stops after the standalone app in build\dist.
param([switch]$AppOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"

function Invoke-Step($what, $file, $arguments) {
    Write-Host "== $what"
    $p = Start-Process $file $arguments -NoNewWindow -Wait -PassThru -WorkingDirectory $root
    if ($p.ExitCode) { throw "$what failed ($($p.ExitCode))" }
}

New-Item -ItemType Directory -Force "$root\build" | Out-Null
if ($env:GITHUB_REPOSITORY) { [IO.File]::WriteAllText("$root\build\update_source.txt", $env:GITHUB_REPOSITORY) }
Invoke-Step 'Packages' $python '-m pip install --quiet --disable-pip-version-check -r requirements.txt pyinstaller -c packaging\constraints.txt'
Invoke-Step 'Icon' $python 'packaging\make_icon.py build\app.ico'
Invoke-Step 'App' $python '-m PyInstaller --noconfirm --clean --log-level WARN --distpath build\dist --workpath build\work packaging\app.spec'
Invoke-Step 'Licenses' $python 'packaging\add_licenses.py build\dist\Musync'

# The extension sits next to the program, where a browser can load it from.
$app = "$root\build\dist\Musync"
Copy-Item "$root\browser_extension" $app -Recurse -Force
Invoke-Step 'Self-test' "$app\Musync.exe" '--self-test build\self-test.txt'
Get-Content "$root\build\self-test.txt"
Remove-Item "$app\browser_extension" -Recurse -Force  # the installer adds it itself
if ($AppOnly) { return }

$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 is not installed. Get it from jrsoftware.org.' }
$version = [regex]::Match((Get-Content "$root\musync\__init__.py" -Raw), '__version__ = "(.+?)"').Groups[1].Value
Invoke-Step 'Installer' $iscc "/Qp /DAppVersion=$version packaging\installer.iss"
Get-Item "$root\dist\Musync-Setup.exe" | Select-Object Name, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } }
