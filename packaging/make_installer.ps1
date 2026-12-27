# Makes dist\Musync-Setup.exe from the app in build\dist. Needs Inno Setup 6 (jrsoftware.org).
param([string]$Option)  # one more for Inno Setup, such as /DName=value
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot

function Get-Compiler {
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if ($env:GITHUB_ACTIONS -eq 'true' -and -not (Get-Compiler)) { choco install innosetup --yes --no-progress }
$iscc = Get-Compiler
if (-not $iscc) { throw 'Inno Setup 6 is not installed. Get it from jrsoftware.org.' }

$version = [regex]::Match((Get-Content "$root\musync\__init__.py" -Raw), '__version__ = "(.+?)"').Groups[1].Value
Write-Host '== Installer'
$p = Start-Process $iscc "/Qp /DAppVersion=$version $Option packaging\installer.iss" -NoNewWindow -Wait -PassThru -WorkingDirectory $root
if ($p.ExitCode) { throw "Installer failed ($($p.ExitCode))" }
Get-Item "$root\dist\Musync-Setup.exe" | Select-Object Name, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } }
