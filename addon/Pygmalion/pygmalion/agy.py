"""Pedidos do painel pelo Antigravity de terminal (agy), com a conta do usuário.

Roda o programa oficial, sem tocar no login. As permissões valem só para o pedido:
liberam as ferramentas do Pygmalion e negam comandos e escrita de arquivos.
"""
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from .ponte import arquivo_sessao

PERMISSOES = {"permissions": {"allow": ["mcp(pygmalion/*)"], "deny": ["command(*)", "write_file(*)"]}}
_SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ErroAgy(Exception):
    """Falha com mensagem pronta para mostrar ao usuário."""


def comando():
    """Comando para iniciar o agy, ou None se não estiver instalado."""
    padrao = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
    programa = shutil.which("agy") or (str(padrao) if padrao.is_file() else None)
    return [programa] if programa else None


def modelos():
    """Lista de (código, nome) oferecidos à conta."""
    saida = subprocess.run(
        [*comando(), "models"], capture_output=True, encoding="utf-8", errors="replace", timeout=40,
        stdin=subprocess.DEVNULL, creationflags=_SEM_JANELA)
    pares = [linha.split("\t", 1) for linha in saida.stdout.splitlines() if "\t" in linha]
    return [(codigo.strip(), nome.strip()) for codigo, nome in pares]


class Conversa:
    def __init__(self):
        self._id = None
        self._processo = None
        self._parado = threading.Event()

    def pedir(self, texto, modelo, ao_texto):
        """Bloqueia até o fim. Devolve "pronto" ou "parado"; as etapas chegam pela ponte."""
        base = comando()
        if not base:
            raise ErroAgy("Não achei o Antigravity de terminal (agy) neste computador.")
        # O = evita que um pedido começado por "-" vire opção do programa.
        args = [*base, f"--print={texto}", "--no-server", "--disable-slash-commands",
                "--output-format", "stream-json", "--settings", json.dumps(PERMISSOES)]
        if modelo:
            args += ["--model", modelo]
        if self._id:
            args += ["--conversation", self._id]
        pasta = arquivo_sessao().parent / "trabalho"  # vazia: ele não lê o projeto de ninguém
        pasta.mkdir(parents=True, exist_ok=True)
        self._parado.clear()
        resultado, escreveu = None, False
        with tempfile.TemporaryFile() as erros:
            try:
                self._processo = subprocess.Popen(
                    args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=erros, cwd=str(pasta),
                    creationflags=_SEM_JANELA)
            except OSError as erro:
                raise ErroAgy(f"O Antigravity não abriu: {erro}") from erro
            if self._parado.is_set():
                self.parar()
            with self._processo as processo:
                for linha in processo.stdout:
                    try:
                        evento = json.loads(linha)
                    except ValueError:
                        continue
                    if not isinstance(evento, dict):
                        continue
                    self._id = evento.get("conversation_id") or self._id
                    passo = evento.get("step_update") or {}
                    if passo.get("step_type") == "agent_response":
                        if passo.get("text_delta"):
                            escreveu = True
                            ao_texto(passo["text_delta"])
                        if passo.get("state") == "DONE":
                            ao_texto("\n\n")
                    resultado = evento.get("result") or resultado
            erros.seek(0)
            detalhe = erros.read().decode("utf-8", "replace").strip()
        self._processo = None
        if self._parado.is_set():
            return "parado"
        if not resultado or resultado.get("status") != "SUCCESS":
            motivo = str((resultado or {}).get("error") or detalhe[-300:] or "sem explicação")
            raise ErroAgy(f"O Antigravity não terminou o pedido: {motivo}")
        if not escreveu and resultado.get("response"):
            ao_texto(resultado["response"])
        return "pronto"

    def parar(self):
        self._parado.set()
        processo = self._processo
        if processo is None or processo.poll() is not None:
            return
        if os.name == "nt":  # encerra também o servidor MCP que ele abriu
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(processo.pid)], capture_output=True,
                           creationflags=_SEM_JANELA)
        else:
            processo.terminate()
