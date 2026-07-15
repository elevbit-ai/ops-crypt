Set-Location $PSScriptRoot
pip install -r requirements.txt -q
python -m PyInstaller --noconfirm "OpS Crypt.spec"
Write-Host "EXE: $PSScriptRoot\dist\OpS Crypt.exe" -ForegroundColor Green