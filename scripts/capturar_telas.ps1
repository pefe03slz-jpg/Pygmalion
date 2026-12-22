# Gera as imagens de docs/telas num perfil isolado do FreeCAD, com respostas simuladas.
param([string]$FreeCAD = "$env:LOCALAPPDATA\Programs\FreeCAD 1.1")
$ErrorActionPreference = 'Stop'
$raiz = Split-Path $PSScriptRoot -Parent
$temp = Join-Path $raiz '.tmp'
$perfil = Join-Path $temp 'perfil'
New-Item -ItemType Directory -Force $perfil | Out-Null
$cfg = Join-Path $env:APPDATA 'FreeCAD\v1-1\user.cfg'
if (Test-Path $cfg) { Copy-Item $cfg $perfil -Force }
foreach ($f in '.env', 'resultado.txt') { if (Test-Path "$temp\$f") { Remove-Item "$temp\$f" } }
$env:FREECAD_USER_HOME = $perfil
$env:PYGMALION_RAIZ = $raiz
$env:PYGMALION_TEMP = $temp
$env:PYGMALION_SESSAO = $temp
Start-Process "$FreeCAD\bin\freecad.exe" -ArgumentList "`"$raiz\tests\capturar_telas.py`"" -Wait
Get-Content "$temp\resultado.txt"
