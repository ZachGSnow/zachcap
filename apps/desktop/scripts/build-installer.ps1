<#
.SYNOPSIS
    Builds ZachCap's Windows installer (NSIS), with the engine and uv inside it.
.DESCRIPTION
    Copies the engine's tracked files (its source, pyproject.toml and uv.lock; no venv or
    caches) and uv into src-tauri\installer\, then runs `tauri build` with
    tauri.installer.conf.json, which turns bundling on and adds both as resources. uv is
    downloaded from its GitHub release at a pinned version and checked against a pinned
    SHA-256. On first launch the installed app sets the engine up with that uv (see set_up in
    src-tauri\src\lib.rs). Prints the installer's path and SHA-256.

    Run from a clean checkout of the commit being released: the BUILD stamp records it, and
    the installed app sets its engine up again whenever the stamp changes. A tree with
    uncommitted changes is refused unless -AllowDirty is given (for a test build).

    The installer's own pages are in src-tauri\windows: Tauri's template with them
    (installer.nsi), so another version of the Tauri CLI than it was made from is refused,
    and their pictures (art), which are made into bitmaps here.

    ZachCap's own code goes in as a wheel built here with that uv, so the installed app only
    installs pinned, hash-checked files and never fetches a build tool. The tools that build
    it here are pinned with hashes as well (build-constraints.txt).

    With -Sign, zachcap.exe, its uninstaller and the installer are signed with ZachCap's
    certificate (Certum's Open Source Code Signing, in the name update.rs checks before it
    installs an update), with an RFC 3161 timestamp from Certum, so the signatures stay valid
    after the certificate expires. Its key is in Certum's cloud: connect SimplySign Desktop
    first, with the code from the SimplySign app; it may ask for its PIN at each signature.
    The installer's signature is checked before it is printed. -Thumbprint picks another
    certificate in Cert:\CurrentUser\My, for a test build (-AllowDirty).
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File apps\desktop\scripts\build-installer.ps1
.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File apps\desktop\scripts\build-installer.ps1 -Sign
#>
param(
    [switch]$AllowDirty,
    [switch]$Sign,
    # ZachCap's certificate, from Certum, valid to 2027-12-03.
    [string]$Thumbprint = '2429A7E66CE4BB373CD5E93B63492B7A546A230A'
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$TauriCli = '2.13.0'
$UvVersion = '0.13.9'
$UvZipSha256 = 'edd61f7f5728a56cc62455386661860bdfc7bab65872f39b0c25bdcc1d8e1beb'
$TimestampUrl = 'http://time.certum.pl'
$UvLicenses = @{
    'LICENSE-MIT'    = '860e3d7a86b84e6a7012c7a635fc64df475cebc6cce34dfeb73a5982ec58176c'
    'LICENSE-APACHE' = 'c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4'
}

$desktop = Split-Path $PSScriptRoot -Parent
$repo = Split-Path (Split-Path $desktop -Parent) -Parent
$tauri = Join-Path $desktop 'src-tauri'
$stage = Join-Path $tauri 'installer'
$cache = Join-Path $tauri 'target\installer-cache'

function Get-Download([string]$Url, [string]$Path, [string]$Sha256) {
    if (-not (Test-Path $Path) -or (Get-FileHash $Path -Algorithm SHA256).Hash -ne $Sha256) {
        Invoke-WebRequest -Uri $Url -OutFile $Path -UseBasicParsing
    }
    $actual = (Get-FileHash $Path -Algorithm SHA256).Hash
    if ($actual -ne $Sha256) {
        Remove-Item $Path -Force
        throw "$Url has SHA-256 $actual, expected $Sha256"
    }
}

# The template is this CLI's, with ZachCap's pages (its header says how to bring it to another).
$cli = (Get-Content (Join-Path $desktop 'node_modules\@tauri-apps\cli\package.json') -Raw | ConvertFrom-Json).version
if ($cli -ne $TauriCli) {
    throw "The installer's template (src-tauri\windows\installer.nsi) was made from Tauri CLI $TauriCli, and node_modules has ${cli}: run 'npm ci' in apps\desktop, or bring the template up to $cli (its header says how)"
}

# Signing: the certificate has to be here with its key (SimplySign Desktop connected), valid now,
# and in the name installed copies take an update from (update.rs), unless this is a test build.
if ($Sign) {
    $certificate = Get-Item -LiteralPath "Cert:\CurrentUser\My\$Thumbprint" -ErrorAction SilentlyContinue
    if (-not $certificate -or -not $certificate.HasPrivateKey) {
        throw "The certificate $Thumbprint isn't in Cert:\CurrentUser\My with its key: connect SimplySign Desktop (with the code from the SimplySign app) and run this again"
    }
    if ((Get-Date) -lt $certificate.NotBefore -or (Get-Date) -gt $certificate.NotAfter) {
        throw "The certificate is valid from $($certificate.NotBefore) to $($certificate.NotAfter) only"
    }
    $signer = $certificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false)
    $publisher = [regex]::Match((Get-Content (Join-Path $tauri 'src\update.rs') -Raw), 'pub const PUBLISHER: &str = "([^"]+)";').Groups[1].Value
    if (-not $publisher) { throw 'No PUBLISHER in src-tauri\src\update.rs' }
    if ($signer -ne $publisher -and -not $AllowDirty) {
        throw "The certificate is ${signer}'s, and installed copies take an update only from $publisher (update.rs): pass -AllowDirty for a test build"
    }
}

if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force (Join-Path $stage 'engine'), (Join-Path $stage 'uv'), $cache | Out-Null

# The engine: what git tracks, so nothing local (a venv, caches, test output) goes along.
$files = git -C $repo ls-files -- engine/pyproject.toml engine/uv.lock engine/README.md engine/src
if ($LASTEXITCODE -ne 0 -or -not $files) { throw 'git ls-files found no engine files' }
foreach ($file in $files) {
    $target = Join-Path $stage ($file -replace '^engine/', 'engine/')
    New-Item -ItemType Directory -Force (Split-Path $target -Parent) | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo $file) -Destination $target
}
$version = (Get-Content (Join-Path $tauri 'tauri.conf.json') -Raw | ConvertFrom-Json).version
$commit = git -C $repo rev-parse --short HEAD
$dirty = if (git -C $repo status --porcelain) { '+local-changes' } else { '' }
if ($dirty -and -not $AllowDirty) { throw 'The working tree has uncommitted changes: commit them, or pass -AllowDirty for a test build' }
$stamp = "$version $commit$dirty $((Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'))"
[IO.File]::WriteAllText((Join-Path $stage 'engine\BUILD'), $stamp)

# uv, pinned and checked, with its licenses (MIT or Apache-2.0).
$zip = Join-Path $cache "uv-$UvVersion.zip"
Get-Download "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip" $zip $UvZipSha256
$unpacked = Join-Path $cache "uv-$UvVersion"
if (Test-Path $unpacked) { Remove-Item $unpacked -Recurse -Force }
Expand-Archive -LiteralPath $zip -DestinationPath $unpacked
Copy-Item (Join-Path $unpacked 'uv.exe') (Join-Path $stage 'uv\uv.exe')
foreach ($license in $UvLicenses.GetEnumerator()) {
    $path = Join-Path $cache "uv-$UvVersion-$($license.Key)"
    Get-Download "https://raw.githubusercontent.com/astral-sh/uv/$UvVersion/$($license.Key)" $path $license.Value
    Copy-Item $path (Join-Path $stage "uv\$($license.Key)")
}

# The first start installs from the lock as shipped, then the wheel of the BUILD stamp's version
# (set_up and wheel_for in lib.rs): with a stale lock or another version, every one would fail.
$uv = Join-Path $stage 'uv\uv.exe'
$engine = Join-Path $stage 'engine'
& $uv lock --check --project $engine --no-config
if ($LASTEXITCODE -ne 0) { throw "engine\uv.lock doesn't match engine\pyproject.toml: run 'uv lock' in engine and commit it" }

# ZachCap's own code as a wheel, from the staged copy (only what git tracks), by build tools
# pinned with hashes (build-constraints.in says how to refresh them).
& $uv build $engine --wheel --out-dir (Join-Path $engine 'wheel') --no-config `
    --build-constraints (Join-Path $PSScriptRoot 'build-constraints.txt') --require-hashes
if ($LASTEXITCODE -ne 0) { throw "uv build failed ($LASTEXITCODE)" }
$wheel = "zachcap-$version-py3-none-any.whl"
$built = @(Get-ChildItem (Join-Path $engine 'wheel') -Filter '*.whl').Name -join ', '
if ($built -ne $wheel) {
    throw "The app installs $wheel (the version in src-tauri\tauri.conf.json), but uv built '$built' (the one in engine\pyproject.toml): give both the same version, run 'uv lock' in engine and commit"
}

# The pictures of the installer's pages as the bitmaps NSIS takes: 24 bits, nothing transparent.
Add-Type -AssemblyName System.Drawing
$art = New-Item -ItemType Directory -Force (Join-Path $stage 'art')
$pictures = @(Get-ChildItem (Join-Path $tauri 'windows\art') -Filter '*.png')
foreach ($file in $pictures) {
    $picture = [Drawing.Image]::FromFile($file.FullName)
    $bitmap = New-Object Drawing.Bitmap $picture.Width, $picture.Height, ([Drawing.Imaging.PixelFormat]::Format24bppRgb)
    $canvas = [Drawing.Graphics]::FromImage($bitmap)
    $canvas.Clear([Drawing.Color]::White)
    $canvas.DrawImage($picture, 0, 0, $picture.Width, $picture.Height)
    $bitmap.Save((Join-Path $art.FullName "$($file.BaseName).bmp"), [Drawing.Imaging.ImageFormat]::Bmp)
    $canvas.Dispose(); $bitmap.Dispose(); $picture.Dispose()
}

Write-Host "Staged engine ($(@($files).Count) files and its wheel, BUILD $stamp), uv $UvVersion and $($pictures.Count) pictures"

# Tauri signs zachcap.exe, the uninstaller (the template's !uninstfinalize) and the installer with
# signtool: /sha1 <thumbprint> /fd sha256 /tr <timestamp> /td sha256.
$configs = @('--config', 'src-tauri/tauri.installer.conf.json')
if ($Sign) {
    $signing = @{ bundle = @{ windows = @{
                certificateThumbprint = $Thumbprint
                digestAlgorithm       = 'sha256'
                timestampUrl          = $TimestampUrl
                tsp                   = $true
            } } } | ConvertTo-Json -Depth 4
    [IO.File]::WriteAllText((Join-Path $stage 'sign.conf.json'), $signing)
    $configs += @('--config', 'src-tauri/installer/sign.conf.json')
}

Push-Location $desktop
try {
    $env:Path = "C:\Program Files\nodejs;$env:Path"
    npx tauri build @configs
    if ($LASTEXITCODE -ne 0) { throw "tauri build failed ($LASTEXITCODE)" }
}
finally { Pop-Location }

$installer = Get-ChildItem (Join-Path $tauri 'target\release\bundle\nsis') -Filter "*_${version}_x64-setup.exe" |
    Sort-Object LastWriteTime | Select-Object -Last 1
if (-not $installer) { throw 'No installer was built' }
if ($Sign) {
    # The installer. zachcap.exe and the uninstaller inside it were signed in the same run (Tauri
    # puts the unsigned zachcap.exe back in target\release afterwards).
    $signature = Get-AuthenticodeSignature -LiteralPath $installer.FullName
    if ($signature.SignerCertificate.Thumbprint -ne $Thumbprint -or -not $signature.TimeStamperCertificate) {
        throw "$($installer.Name) isn't signed with $Thumbprint and timestamped"
    }
    if ($signature.Status -ne 'Valid') {
        throw "Windows doesn't accept the installer's signature: $($signature.StatusMessage)"
    }
}
$hash = (Get-FileHash $installer.FullName -Algorithm SHA256).Hash.ToLower()
Write-Host "`nInstaller: $($installer.FullName)"
Write-Host "Size:      $([math]::Round($installer.Length / 1MB, 1)) MB"
Write-Host "SHA-256:   $hash"
if ($Sign) {
    $stamped = $signature.TimeStamperCertificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false)
    Write-Host "Signed:    by $signer, timestamped by $stamped"
}
