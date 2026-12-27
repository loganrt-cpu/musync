# Gets a release signed by SignPath. What's inside an installer can't be signed any more,
# so it takes two rounds: first the program and its uninstaller, then the installer made
# from them. release.yml runs these steps in this order. After each of the first two, it
# sends build\to_sign to SignPath and gets it back, signed, in build\signed.
# Meant for GitHub's build machines, like the rest of that.
param(
    [Parameter(Mandatory)][ValidateSet('program', 'installer', 'finish')][string]$Step,
    [switch]$Trial  # signed with SignPath's test certificate
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true') { throw 'Only for GitHub Actions.' }
$root = Split-Path $PSScriptRoot
$program = "$root\build\dist\Musync\Musync.exe"
$setup = "$root\dist\Musync-Setup.exe"
$uninstallers = "$root\build\uninstaller"
$length = (Get-Item $program).VersionInfo.ProductVersion.Length  # signpath.xml says why

function Send-File($file, $name) {
    $to = "$root\build\to_sign\$name"
    New-Item -ItemType Directory -Force (Split-Path $to) | Out-Null
    Copy-Item $file $to
}

function Receive-File($name, $to) {
    $file = "$root\build\signed\$name"
    $signature = Get-AuthenticodeSignature $file
    if ($Trial -and $signature.SignerCertificate) {
        # No PC trusts the test certificate. This one is thrown away after the run, so it may.
        $trusted = Get-Item Cert:\LocalMachine\Root
        $trusted.Open('ReadWrite')
        $trusted.Add($signature.SignerCertificate)
        $trusted.Close()
        $signature = Get-AuthenticodeSignature $file
    }
    if ($signature.Status -ne 'Valid') { throw "$name came back without a valid signature ($($signature.Status))." }
    # Without the time, it would only count until the certificate runs out.
    if (-not $signature.TimeStamperCertificate) { throw "The signature of $name doesn't say when it was made." }
    Copy-Item $file $to
    "$name is signed by $($signature.SignerCertificate.Subject)"
}

switch ($Step) {
    'program' {
        # The first time, Inno Setup only makes the uninstaller, and stops because it isn't signed.
        New-Item -ItemType Directory -Force $uninstallers | Out-Null
        try { & "$PSScriptRoot\make_installer.ps1" "/DSignedUninstallerDir=$uninstallers" } catch { "$_, as it should" }
        $made = @(Get-Item "$uninstallers\*.e32")
        if ($made.Count -ne 1) { throw 'Inno Setup made no uninstaller.' }
        Send-File $program 'Musync.exe'
        Send-File $made[0] "$length\Uninstall.exe"  # SignPath doesn't know .e32
    }
    'installer' {
        Receive-File 'Musync.exe' $program
        Receive-File "$length\Uninstall.exe" (Get-Item "$uninstallers\*.e32")
        & "$PSScriptRoot\make_installer.ps1" "/DSignedUninstallerDir=$uninstallers"
        Remove-Item "$root\build\to_sign" -Recurse
        Send-File $setup "$length\Musync-Setup.exe"
    }
    'finish' {
        Receive-File "$length\Musync-Setup.exe" $setup
    }
}
