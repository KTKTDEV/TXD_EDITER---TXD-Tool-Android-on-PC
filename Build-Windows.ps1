$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
$distPath = "dist-v0.2.7"

uv sync --extra dev
uv run pytest -q
uv run flet pack `
    -D `
    -n MobileTXDStudio `
    --distpath $distPath `
    --product-name "TXD Editor" `
    --file-description "TXD Tool for Android on PC" `
    --product-version 0.2.7 `
    --file-version 0.2.7.0 `
    -y `
    app.py

Write-Host "Built: $PSScriptRoot\$distPath\MobileTXDStudio\MobileTXDStudio.exe"
