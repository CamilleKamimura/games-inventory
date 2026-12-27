$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error "uv nao encontrado. Instale-o seguindo https://docs.astral.sh/uv/getting-started/installation/."
}

Set-Location $projectRoot

& uv python install 3.15
if ($LASTEXITCODE -ne 0) {
    throw "Falha ao instalar o Python 3.15 gerenciado pelo uv."
}

& uv sync --python 3.15 --locked
if ($LASTEXITCODE -ne 0) {
    throw "Falha ao sincronizar as dependencias do projeto."
}

Write-Output "Ambiente configurado. Execute: uv run python -m game_inventory"
