<#
.SYNOPSIS
  Builds the Kindle 4 dashboard package and copies it to a USB-connected Kindle.  v5.0.1

.DESCRIPTION
  1. Downloads the kindle-dash release (xh HTTPS client, next-wakeup scheduler, power-saving loop)
     from github.com/pascalw/kindle-dash (MIT licence) - ARM binaries built for the Kindle 4.
  2. Overlays this project's settings, test script, sleeping screen and KUAL menu.
  3. Detects the Kindle drive, reports what is already installed (jailbreak / KUAL / USBNetwork),
     backs up any previous /dashboard folder, and copies the package across.

  It only ever ADDS files (dashboard\ and extensions\kindle-dash\). It does not touch books,
  the jailbreak, or system files.

.EXAMPLE
  .\setup_kindle.ps1 -DashboardUrl https://YOURNAME.github.io/kindle-dashboard/dashboard.png
  .\setup_kindle.ps1 -DashboardUrl https://... -StageOnly      # build only, do not copy
#>
param(
  [Parameter(Mandatory = $true)][string]$DashboardUrl,
  [string]$KindleDrive,
  [switch]$SkipDownload,
  [switch]$StageOnly
)

$ErrorActionPreference = 'Stop'
$Root       = $PSScriptRoot
$Pkg        = Join-Path $Root 'kindle_package'
$Stage      = Join-Path $Pkg '_stage'
$ReleaseUrl = 'https://github.com/pascalw/kindle-dash/releases/download/v1.0.0-beta.4/kindle-dash-v1.0.0-beta.4.tgz'

function Write-LF([string]$Path, [string]$Text) {
  # Kindle shell scripts must use LF line endings and no BOM.
  $enc = New-Object System.Text.UTF8Encoding($false)
  [System.IO.File]::WriteAllText($Path, $Text.Replace("`r`n", "`n"), $enc)
}

if ($DashboardUrl -notmatch '^https://.+\.png$') {
  throw "DashboardUrl must be an https:// link ending in .png (got: $DashboardUrl)"
}

# ---- 1. stage the package ---------------------------------------------------
$dash = Join-Path $Stage 'dashboard'
if (-not $SkipDownload) {
  if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
  $dl = Join-Path $Stage 'download'
  New-Item -ItemType Directory -Force $dl, $dash | Out-Null
  $tgz = Join-Path $dl 'kindle-dash.tgz'
  Write-Host "Downloading $ReleaseUrl"
  Invoke-WebRequest -Uri $ReleaseUrl -OutFile $tgz -UseBasicParsing
  $hash = (Get-FileHash $tgz -Algorithm SHA256).Hash
  Write-Host ("  {0:N0} bytes, SHA256 {1}" -f (Get-Item $tgz).Length, $hash)
  tar -xzf $tgz -C $dash
  if ($LASTEXITCODE -ne 0) { throw 'tar extraction failed' }
}
foreach ($need in 'dash.sh', 'start.sh', 'xh', 'next-wakeup', 'wait-for-wifi.sh') {
  if (-not (Test-Path (Join-Path $dash $need))) { throw "Staged package is missing $need" }
}

# overlay our settings
New-Item -ItemType Directory -Force (Join-Path $dash 'local') | Out-Null
foreach ($f in 'local\env.sh', 'local\low-battery.sh', 'test-fetch.sh') {
  Write-LF (Join-Path $dash $f) ((Get-Content (Join-Path $Pkg "dashboard\$f") -Raw))
}
$fetch = (Get-Content (Join-Path $Pkg 'dashboard\local\fetch-dashboard.sh') -Raw).Replace('__DASHBOARD_URL__', $DashboardUrl)
Write-LF (Join-Path $dash 'local\fetch-dashboard.sh') $fetch
New-Item -ItemType Directory -Force (Join-Path $dash 'local\state'), (Join-Path $dash 'logs') | Out-Null

# our night screen replaces the stock one
& python -I (Join-Path $Root 'render_dashboard.py') --sleeping --out (Join-Path $dash 'sleeping.png') | Out-Host
if ($LASTEXITCODE -ne 0) { throw 'could not render sleeping.png' }

$ext = Join-Path $Stage 'extensions\kindle-dash'
New-Item -ItemType Directory -Force $ext | Out-Null
foreach ($f in 'config.xml', 'menu.json') {
  Write-LF (Join-Path $ext $f) (Get-Content (Join-Path $Pkg "extensions\kindle-dash\$f") -Raw)
}
Write-Host "Package staged at $Stage" -ForegroundColor Green
if ($StageOnly) { return }

# ---- 2. find the Kindle -----------------------------------------------------
if ($KindleDrive) {
  if ($KindleDrive -match '^[A-Za-z]:?\\?$') { $kroot = ($KindleDrive.Substring(0, 1) + ':\') }
  else { $kroot = (Resolve-Path $KindleDrive).Path.TrimEnd('\') + '\' }   # full folder path (testing)
} else {
  $cands = @(Get-Volume | Where-Object {
      $_.DriveLetter -and $_.DriveType -eq 'Removable' -and
      (Test-Path "$($_.DriveLetter):\system") -and (Test-Path "$($_.DriveLetter):\documents")
    })
  if ($cands.Count -eq 0) {
    throw 'No Kindle found. Plug it in with the USB cable (screen should say "USB Drive Mode"), then re-run. Or pass -KindleDrive E:'
  }
  if ($cands.Count -gt 1) { throw 'More than one Kindle-like drive found; pass -KindleDrive explicitly.' }
  $kroot = "$($cands[0].DriveLetter):\"
}
Write-Host "Kindle drive: $kroot" -ForegroundColor Cyan
if (-not ((Test-Path (Join-Path $kroot 'system')) -and (Test-Path (Join-Path $kroot 'documents')))) {
  throw "$kroot does not look like a Kindle (no system\ and documents\ folders). Aborting."
}

# ---- 3. report what is installed ---------------------------------------------
function Show-Check($label, $ok, $hint) {
  if ($ok) { Write-Host ("  [x] {0}" -f $label) -ForegroundColor Green }
  else     { Write-Host ("  [ ] {0}  -> {1}" -f $label, $hint) -ForegroundColor Yellow }
}
$docs = Get-ChildItem (Join-Path $kroot 'documents') -Force -ErrorAction SilentlyContinue | ForEach-Object Name
Write-Host 'Kindle state:'
Show-Check 'Jailbreak book ("You are Jailbroken")' ([bool]($docs -match 'jailbr')) 'not seen; may still be fine if you removed it'
$hasKual = [bool]($docs -match 'kual')
Show-Check 'KUAL launcher (KUAL book in documents\)' $hasKual 'not found: start the dashboard over SSH instead (see README, "No KUAL")'
Show-Check 'MRPI packages folder (mrpackages\)'     (Test-Path (Join-Path $kroot 'mrpackages')) 'optional'
Show-Check 'USBNetwork (usbnet\ folder)'            (Test-Path (Join-Path $kroot 'usbnet'))     'recommended for debugging over SSH'

# ---- 4. copy ------------------------------------------------------------------
$target = Join-Path $kroot 'dashboard'
if (Test-Path $target) {
  $bak = Join-Path $kroot ('dashboard.bak-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
  Rename-Item $target $bak
  Write-Host "Existing dashboard folder renamed to $(Split-Path $bak -Leaf)"
}
Copy-Item $dash $target -Recurse
$extRoot = Join-Path $kroot 'extensions'
New-Item -ItemType Directory -Force $extRoot | Out-Null
$extTarget = Join-Path $extRoot 'kindle-dash'
if (Test-Path $extTarget) { Remove-Item $extTarget -Recurse -Force }
Copy-Item $ext $extTarget -Recurse

Write-Host ''
Write-Host 'Copied:' -ForegroundColor Green
Write-Host "  $target"
Write-Host "  $extTarget"
Write-Host ''
Write-Host 'Next: eject the Kindle (Windows tray > Eject), unplug, then'
if ($hasKual) {
  Write-Host '   in KUAL run: 1. "Test download (safe)"  then  2. "Start dashboard"'
} else {
  Write-Host '   no KUAL found: start over SSH (README, "No KUAL"):'
  Write-Host '   sh /mnt/us/dashboard/test-fetch.sh   then   sh /mnt/us/dashboard/start.sh'
}
Write-Host 'To get the normal Kindle UI back: hold the power switch ~20 s to reboot.'
