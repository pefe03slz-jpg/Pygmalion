<#
Instala o Pygmalion no FreeCAD do usuário atual.
A pasta Mod recebe um atalho (junction) para este projeto, então mudanças no
código valem ao reabrir o FreeCAD.
#>
param(
    [string]$FreeCAD,
    [string]$PastaMod = (Join-Path $env:APPDATA 'FreeCAD\v1-1\Mod')
)
$ErrorActionPreference = 'Stop'
$raiz = Split-Path $PSScriptRoot -Parent
$addon = Join-Path $raiz 'addon\Pygmalion'

if (-not $FreeCAD) {
    $FreeCAD = Get-ChildItem "$env:LOCALAPPDATA\Programs", $env:ProgramFiles -Directory -Filter 'FreeCAD 1.*' -ErrorAction SilentlyContinue |
        Sort-Object Name -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $FreeCAD) { throw 'FreeCAD 1.x nao encontrado. Informe a pasta com -FreeCAD.' }
$python = Join-Path $FreeCAD 'bin\python.exe'

$vendor = Join-Path $addon 'vendor'
if (-not ((Test-Path (Join-Path $vendor 'anthropic')) -and (Test-Path (Join-Path $vendor 'mcp')))) {
    & $python -m pip install --disable-pip-version-check --only-binary :all: --upgrade --target $vendor -r (Join-Path $raiz 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao baixar as dependencias.' }
}

$destino = Join-Path $PastaMod 'Pygmalion'
if (Test-Path $destino) {
    $item = Get-Item $destino -Force
    if ($item.LinkType -ne 'Junction' -or $item.Target -ne $addon) {
        throw "Ja existe outra pasta em $destino. Remova-a e rode de novo."
    }
} else {
    New-Item -ItemType Directory -Force $PastaMod | Out-Null
    New-Item -ItemType Junction -Path $destino -Target $addon | Out-Null
}
Write-Host "Pygmalion instalado em $destino. Reabra o FreeCAD."
