# Asks Windows which files of the app Smart App Control would block. Many Windows 11
# PCs have that on, and Musync can't open there without them. If it's a library's, the
# release stops: then constraints.txt needs another version of that library.
# Meant for GitHub's machines with Windows Server 2025, which come with its rules. It
# changes the PC it runs on, so it refuses to run anywhere else.
param([switch]$Signed)  # Musync's own files are signed too, see sign.ps1
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true') { throw 'Only for GitHub Actions.' }

# Nobody can know these, because they're new in every version. Only signing them helps.
$ours = 'Musync.exe', 'unins000.exe', 'Musync-Setup.exe', 'Musync-Setup.tmp'
$app = "$env:LOCALAPPDATA\Programs\Musync"
$log = 'Microsoft-Windows-CodeIntegrity/Operational'
$rules = "$env:RUNNER_TEMP\rules.xml"

function Invoke-Tool([string]$tool, [string[]]$options) {
    & $tool @options
    if ($LASTEXITCODE) { throw "$tool failed ($LASTEXITCODE)" }
}
Add-Type -Namespace Musync -Name Windows -MemberDefinition @'
[DllImport("kernel32", CharSet = CharSet.Unicode)]
public static extern IntPtr LoadLibraryExW(string file, IntPtr nothing, uint how);
'@

# Smart App Control's own rules, except that they only report here.
[xml]$xml = Get-Content "$env:windir\schemas\CodeIntegrity\ExamplePolicies\SmartAppControl.xml"
foreach ($rule in @($xml.SiPolicy.Rules.Rule)) {
    # With this one, only Windows itself can put them into force.
    if ($rule.Option -like '*Conditional Windows Lockdown*') { [void]$xml.SiPolicy.Rules.RemoveChild($rule) }
}
$xml.Save($rules)
Set-CIPolicyIdInfo -FilePath $rules -PolicyName 'Smart App Control, only reporting' -ResetPolicyID | Out-Null
Set-RuleOption -FilePath $rules -Option 3  # report instead of block
$binary = "$env:RUNNER_TEMP\$(([xml](Get-Content $rules)).SiPolicy.PolicyID).cip"
ConvertFrom-CIPolicy -XmlFilePath $rules -BinaryFilePath $binary | Out-Null
Invoke-Tool appidtel.exe 'start'  # what asks Microsoft whether it knows a file
Invoke-Tool citool.exe '--update-policy', $binary, '-json'

$setup = Start-Process 'dist\Musync-Setup.exe' '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' -PassThru -Wait
if ($setup.ExitCode) { throw "Installing failed ($($setup.ExitCode))" }
$files = @(Get-ChildItem $app -Recurse -File | Where-Object {
    $_.Extension -in '.dll', '.pyd', '.exe' -and $_.Name -notin $ours
} | ForEach-Object FullName)
if ($files.Count -lt 50) { throw "Only $($files.Count) files to check. Where are the others?" }

# And one that nobody can know, a changed copy. Once that's reported, the others are too.
$unknown = "$app\unknown.dll"
[IO.File]::WriteAllBytes($unknown, [IO.File]::ReadAllBytes("$app\_internal\SDL2.dll") + [guid]::NewGuid().ToByteArray())
foreach ($file in "$app\Musync.exe", "$app\unins000.exe" + $files + $unknown) {
    # 1: only load it, don't run anything in it
    $loaded = [Musync.Windows]::LoadLibraryExW($file, [IntPtr]::Zero, 1) -ne [IntPtr]::Zero
    # The uninstaller is for 32 bits, so this only gets as far as checking it.
    if (-not $loaded -and $file -notlike '*\unins000.exe') { throw "Can't load $file" }
}
foreach ($i in 1..30) {
    $reported = @(Get-WinEvent -FilterHashtable @{ LogName = $log; Id = 3076 } -ErrorAction SilentlyContinue |
        ForEach-Object { if ($_.Properties[1].Value -match '(?<=\\Programs\\Musync\\).+|Musync-Setup\.(exe|tmp)$') { $Matches[0] } } |
        Sort-Object -Unique)
    if ($reported -contains 'unknown.dll') { break }
    Start-Sleep 2
}
if ($reported -notcontains 'unknown.dll') { throw "Windows didn't report a file that nobody can know, so this check doesn't work." }

$blocked = @($reported | Where-Object { $_ -ne 'unknown.dll' -and ($Signed -or $_ -notin $ours) })
if ($blocked) {
    $blocked | ForEach-Object { "would be blocked: $_ (signature: $((Get-AuthenticodeSignature "$app\$_" -ErrorAction SilentlyContinue).Status))" }
    throw 'Smart App Control would block these. If Microsoft was only out of reach, running this again helps.'
}
"Smart App Control lets in all $($files.Count) files of the libraries$(if ($Signed) { ', the installer and the app' })."
