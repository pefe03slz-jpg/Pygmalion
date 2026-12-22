"""Registra o servidor MCP no Antigravity ou no Claude Code."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import config

NOME = "pygmalion"


class ErroConexao(Exception):
    pass


def comando():
    import FreeCAD as App

    python = Path(App.getHomePath()) / "bin" / ("python.exe" if sys.platform == "win32" else "python")
    return [str(python), str(config.PASTA_ADDON / "servidor_mcp.py")]


def arquivo_antigravity():
    return Path.home() / ".gemini" / "config" / "mcp_config.json"


def _ler_json(arquivo):
    try:
        texto = arquivo.read_text(encoding="utf-8-sig").strip()
        dados = json.loads(texto) if texto else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise ErroConexao(f"Não consegui ler {arquivo}. Corrija o arquivo e tente de novo.") from None
    if not isinstance(dados, dict) or not isinstance(dados.get("mcpServers", {}), dict):
        raise ErroConexao(f"O formato de {arquivo} não é o esperado.")
    return dados


def antigravity_conectado():
    try:
        python, servidor = comando()
        entrada = _ler_json(arquivo_antigravity()).get("mcpServers", {}).get(NOME)
        return entrada == {"command": python, "args": [servidor]}
    except ErroConexao:
        return False


def conectar_antigravity():
    """Acrescenta só a entrada do Pygmalion e preserva o resto do arquivo."""
    arquivo = arquivo_antigravity()
    dados = _ler_json(arquivo)
    python, servidor = comando()
    entrada = {"command": python, "args": [servidor]}
    if dados.get("mcpServers", {}).get(NOME) == entrada:
        return "O Antigravity já estava conectado."
    try:
        if dados:
            shutil.copy2(arquivo, arquivo.with_name("mcp_config.antes-do-pygmalion.json"))
        dados.setdefault("mcpServers", {})[NOME] = entrada
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        temporario = arquivo.with_name("mcp_config.pygmalion.tmp")
        temporario.write_text(json.dumps(dados, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporario, arquivo)
    except OSError as erro:
        raise ErroConexao(f"Não consegui gravar a configuração: {erro}") from erro
    return "Conectado. Se for usar o aplicativo do Antigravity, reinicie ele."


def programa_claude():
    return shutil.which("claude") or shutil.which("claude", path=str(Path.home() / ".local" / "bin"))


def conectar_claude():
    if NOME in _ler_json(Path.home() / ".claude.json").get("mcpServers", {}):
        return "O Claude Code já estava configurado. Abra uma conversa nova e peça a peça por lá."
    programa = programa_claude()
    if not programa:
        raise ErroConexao("Não achei o Claude Code neste computador.")
    try:
        saida = subprocess.run(
            [programa, "mcp", "add", "--scope", "user", NOME, "--", *comando()], capture_output=True, text=True,
            timeout=30, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as erro:
        raise ErroConexao(f"O Claude Code não respondeu: {erro}") from erro
    if saida.returncode:
        raise ErroConexao(f"O Claude Code recusou: {(saida.stderr or saida.stdout).strip()[:300]}")
    return "Configurado. Abra uma conversa nova no Claude Code e peça a peça por lá."
