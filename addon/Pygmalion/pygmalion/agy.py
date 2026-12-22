"""Pedidos do painel pelo Antigravity de terminal (agy), com a conta do usuário.

Roda o programa oficial, sem tocar no login. As permissões valem só para o pedido:
liberam as ferramentas do Pygmalion e negam comandos e escrita de arquivos.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from . import config, terminal

NOME = "Antigravity"
MODELO, NIVEL = config.MODELO_AGY, config.NIVEL_AGY
PADRAO = terminal.Modelo("", "Padrão da conta")  # sem níveis: o padrão pode ser um modelo que não aceita
PROGRAMA = "Antigravity de terminal"
SITE = "https://antigravity.google/docs/getting-started?tab=cli"
FALTA = (f"Para pedir por aqui, instale o [{PROGRAMA}]({SITE}) e reabra o FreeCAD. "
         "Sem ele, faça os pedidos no aplicativo do Antigravity.")
PERMISSOES = {"permissions": {"allow": ["mcp(pygmalion/*)"], "deny": ["command(*)", "write_file(*)"]}}


def comando():
    """Comando para iniciar o agy, ou None se não estiver instalado."""
    padrao = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
    programa = shutil.which("agy") or (str(padrao) if padrao.is_file() else None)
    return [programa] if programa else None


def modelos():
    """Modelos oferecidos à conta. O agy lista cada nível como um modelo; aqui eles viram um só."""
    saida = subprocess.run(
        [*comando(), "models"], capture_output=True, encoding="utf-8", errors="replace", timeout=40,
        stdin=subprocess.DEVNULL, creationflags=terminal.SEM_JANELA)
    pares = [linha.split("\t", 1) for linha in saida.stdout.splitlines() if "\t" in linha]
    achados = {}  # {código sem o nível: (nome, níveis)}
    for codigo, nome in ((c.strip(), n.strip()) for c, n in pares):
        base, _, nivel = codigo.rpartition("-")
        if base and nivel in terminal.NIVEIS:
            achados.setdefault(base, (nome.rsplit(" (", 1)[0], set()))[1].add(nivel)
        else:
            achados.setdefault(codigo, (nome, set()))
    return [terminal.Modelo(codigo, nome, tuple(n for n in terminal.NIVEIS if n in niveis))
            for codigo, (nome, niveis) in achados.items()]


class Conversa(terminal.Conversa):
    nome = NOME

    def _preparar(self, texto, modelo, nivel):
        base = comando()
        if not base:
            raise terminal.ErroTerminal("Não achei o Antigravity de terminal (agy) neste computador.")
        # O = evita que um pedido começado por "-" vire opção do programa.
        args = [*base, f"--print={texto}", "--no-server", "--disable-slash-commands",
                "--output-format", "stream-json", "--settings", json.dumps(PERMISSOES)]
        if modelo:
            args += ["--model", modelo]
        if nivel:
            args += ["--effort", nivel]
        if self._id:
            args += ["--conversation", self._id]
        return args, None

    def _ler(self, evento, ao_texto):
        self._id = evento.get("conversation_id") or self._id
        passo = evento.get("step_update") or {}
        if passo.get("step_type") == "agent_response":
            if passo.get("text_delta"):
                ao_texto(passo["text_delta"])
            if passo.get("state") == "DONE":
                ao_texto("\n\n")
        resultado = evento.get("result")
        if not resultado:
            return None
        certo = resultado.get("status") == "SUCCESS"
        return certo, resultado.get("response" if certo else "error")
