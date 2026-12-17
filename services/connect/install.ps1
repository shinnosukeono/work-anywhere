# Work Anywhere Connect for the current Windows user. PowerShell 5.1 or newer.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][ValidatePattern('^https://[a-z0-9.-]+(:[0-9]+)?(/connect)?$|^http://(127\.0\.0\.1|localhost):[0-9]+(/connect)?$')][string]$Server,
    [ValidatePattern('^[a-zA-Z0-9_-]{43}$')][string]$Pair,
    [switch]$Autostart
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Use Windows PowerShell on your PC.' }
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Use a normal PowerShell window, not Run as administrator.'
}
$arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
$checksums = @{
    AMD64 = '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38'
    ARM64 = '7b58787a047b400edbfcb539aa3cdb4e2ed77bf0f22cae42b7c01cedd7dd6614'
}
if (!$checksums.ContainsKey($arch)) { throw 'Windows x64 or ARM64 is required.' }
$root = Join-Path $env:LOCALAPPDATA 'WorkAnywhereConnect'
$runtime = Join-Path $root 'runtime'
$python = Join-Path $runtime 'python.exe'
function Assert-ConnectFolder([string]$Folder) {
    $info = Get-Item -LiteralPath $Folder -Force
    if (!$info.PSIsContainer -or ($info.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a regular folder at $Folder"
    }
}
if (!(Test-Path -LiteralPath $root)) {
    [void][IO.Directory]::CreateDirectory($root)
}
Assert-ConnectFolder $root
$owner = (Get-Acl -LiteralPath $root).GetOwner([Security.Principal.SecurityIdentifier])
if ($owner.Value -ne $identity.User.Value) { throw 'The installation folder belongs to another user.' }
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetOwner($identity.User)
$acl.SetAccessRuleProtection($true, $false)
$rule = [Security.AccessControl.FileSystemAccessRule]::new($identity.User, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')
$acl.AddAccessRule($rule)
Set-Acl -LiteralPath $root -AclObject $acl
$temp = Join-Path $root ([Guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($temp)
try {
    if (!(Test-Path -LiteralPath $runtime)) {
        Write-Host 'Preparing the private Python runtime (11 MB)...'
        $zip = Join-Path $temp 'python.zip'
        $url = 'https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-' + $arch.ToLowerInvariant() + '.zip'
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
        if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $checksums[$arch]) {
            throw 'Python download checksum mismatch.'
        }
        $unpacked = Join-Path $temp 'runtime'
        Expand-Archive -LiteralPath $zip -DestinationPath $unpacked
        [IO.Directory]::Move($unpacked,$runtime)
    }
    Assert-ConnectFolder $runtime
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Incomplete private Python runtime.' }
    $app = Join-Path $temp 'connect.pyz'
    $payload = [Convert]::FromBase64String(@'
__PAYLOAD__
'@)
    [IO.File]::WriteAllBytes($app,$payload)
    if ((Get-FileHash -LiteralPath $app -Algorithm SHA256).Hash -ne '__SHA256__') {
        throw 'Connect download checksum mismatch.'
    }
    $options = @('-I','-X','utf8',$app,'install','--server',$Server)
    if ($Pair) { $options += "--pair=$Pair" }
    if ($Autostart) { $options += '--autostart' }
    & $python @options
    if ($LASTEXITCODE -ne 0) { throw 'Connect did not start. See the message above.' }
} finally {
    Remove-Item -LiteralPath $temp -Recurse -Force
}
