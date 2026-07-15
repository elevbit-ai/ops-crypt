# OpS Crypt 1.0 - Publicacao
$ErrorActionPreference = "Continue"
$version  = "1.0"
$buildDir = "C:\Users\franc\ops-crypt-build"
$siteDir  = "C:\Users\franc\PublicServer\ops-suite"
$pubDir   = "C:\Users\franc\Downloads\OpS_Crypt_Publicacao"
$exe      = "$buildDir\dist\OpS Crypt.exe"
$tutorial = "$buildDir\TUTORIAL_OPS_CRYPT.txt"
$zipPkg   = "$pubDir\OpS_Crypt_1.0_Completo.zip"
$report   = "$pubDir\LINKS_PUBLICACAO_OPS_CRYPT.txt"

New-Item -ItemType Directory -Force -Path $pubDir | Out-Null
New-Item -ItemType Directory -Force -Path "$siteDir\downloads\windows" | Out-Null
New-Item -ItemType Directory -Force -Path "$siteDir\downloads\packages" | Out-Null
New-Item -ItemType Directory -Force -Path "$siteDir\tutorials" | Out-Null

if (-not (Test-Path $exe)) {
    Set-Location $buildDir
    powershell -ExecutionPolicy Bypass -File ".\build_exe.ps1"
}

Copy-Item $exe "$siteDir\downloads\windows\OpS Crypt.exe" -Force
Copy-Item $tutorial "$siteDir\tutorials\TUTORIAL_OPS_CRYPT.txt" -Force
Copy-Item $tutorial "$pubDir\TUTORIAL_OPS_CRYPT.txt" -Force
Copy-Item $exe "$pubDir\OpS Crypt.exe" -Force
Copy-Item $exe "$env:USERPROFILE\Downloads\OpS Crypt.exe" -Force -ErrorAction SilentlyContinue

if (Test-Path $zipPkg) { Remove-Item $zipPkg -Force }
Compress-Archive -Path $exe, $tutorial -DestinationPath $zipPkg -Force
Copy-Item $zipPkg "$siteDir\downloads\packages\OpS_Crypt_1.0_Completo.zip" -Force

$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -like "192.168.*" } | Select-Object -First 1).IPAddress
if (-not $ip) { $ip = "127.0.0.1" }

$lines = @(
    "PUBLICACAO OpS Crypt $version - $(Get-Date -Format 'dd/MM/yyyy HH:mm')",
    "Autor: Joaquim Pedro de Morais Filho | USAcomment.com", "",
    "[LOCAL] EXE: $pubDir\OpS Crypt.exe",
    "[LOCAL] ZIP: $zipPkg",
    "[LAN] Suite: http://${ip}:8080/ops-suite/#opscrypt",
    "[LAN] EXE: http://${ip}:8080/ops-suite/downloads/windows/OpS%20Crypt.exe",
    "[LAN] Tutorial: http://${ip}:8080/ops-suite/tutorials/TUTORIAL_OPS_CRYPT.txt", ""
)

try {
    $gf = curl.exe -s -F "file=@$zipPkg" "https://store1.gofile.io/uploadFile"
    $g = $gf | ConvertFrom-Json
    if ($g.status -eq "ok") { $lines += "[GoFile] ZIP: $($g.data.downloadPage)" }
} catch {}

try {
    $gf2 = curl.exe -s -F "file=@$exe" "https://store1.gofile.io/uploadFile"
    $g2 = $gf2 | ConvertFrom-Json
    if ($g2.status -eq "ok") { $lines += "[GoFile] EXE: $($g2.data.downloadPage)" }
} catch {}

$lines | Set-Content $report -Encoding UTF8
Copy-Item $report "$env:USERPROFILE\Downloads\LINKS_OPS_CRYPT_1.0.txt" -Force
Write-Host "Publicacao OpS Crypt concluida: $report" -ForegroundColor Green