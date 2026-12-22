"""Base das IAs que rodam pelo programa oficial de terminal, com a conta do usuário.

O módulo de cada provedor oferece ao painel: NOME, PROGRAMA, SITE, FALTA, MODELO e NIVEL (onde as
escolhas ficam gravadas), PADRAO, comando(), modelos() e Conversa.
"""
import json
import os
import subprocess
import tempfile
import threading
from dataclasses import dataclass

from .ponte import arquivo_sessao

SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


NIVEIS = {"low": "Baixo", "medium": "Médio", "high": "Alto", "xhigh": "Muito alto", "max": "Máximo"}


@dataclass(frozen=True)
class Modelo:
    codigo: str
    nome: str
    niveis: tuple = ()  # níveis de raciocínio aceitos, do menor para o maior


class ErroTerminal(Exception):
    """Falha com mensagem pronta para mostrar ao usuário."""


class Conversa:
    """Um pedido por vez. Cada IA diz como chamar o programa e como ler os eventos dele."""

    nome = ""

    def __init__(self):
        self._id = None
        self._processo = None
        self._parado = threading.Event()

    def _preparar(self, texto, modelo, nivel):
        """Devolve (comando, texto para a entrada do programa ou None)."""
        raise NotImplementedError

    def _ler(self, evento, ao_texto):
        """Trata um evento. No último, devolve (deu certo, resposta ou motivo)."""
        raise NotImplementedError

    def _explicar(self, motivo):
        return f"O {self.nome} não terminou o pedido: {motivo}"

    def pedir(self, texto, modelo, nivel, ao_texto):
        """Bloqueia até o fim. Devolve "pronto" ou "parado"; as etapas chegam pela ponte."""
        pasta = arquivo_sessao().parent / "trabalho"  # vazia: ele não lê o projeto de ninguém
        pasta.mkdir(parents=True, exist_ok=True)
        args, entrada = self._preparar(texto, modelo, nivel)
        self._parado.clear()
        resultado, escreveu = None, False

        def escrever(trecho):
            nonlocal escreveu
            escreveu = escreveu or bool(trecho.strip())
            ao_texto(trecho)

        with tempfile.TemporaryFile() as erros, tempfile.TemporaryFile() as pedido:
            pedido.write((entrada or "").encode("utf-8"))
            pedido.seek(0)
            try:
                self._processo = subprocess.Popen(
                    args, stdin=pedido, stdout=subprocess.PIPE, stderr=erros, cwd=str(pasta),
                    creationflags=SEM_JANELA)
            except OSError as erro:
                raise ErroTerminal(f"O {self.nome} não abriu: {erro}") from erro
            if self._parado.is_set():
                self.parar()
            with self._processo as processo:
                for linha in processo.stdout:
                    try:
                        evento = json.loads(linha)
                    except ValueError:
                        continue
                    if isinstance(evento, dict):
                        resultado = self._ler(evento, escrever) or resultado
            erros.seek(0)
            detalhe = erros.read().decode("utf-8", "replace").strip()
        self._processo = None
        if self._parado.is_set():
            return "parado"
        certo, resposta = resultado or (False, "")
        if not certo:
            raise ErroTerminal(self._explicar(str(resposta or detalhe[-300:] or "sem explicação")))
        if not escreveu and resposta:
            ao_texto(resposta)
        return "pronto"

    def parar(self):
        self._parado.set()
        processo = self._processo
        if processo is None or processo.poll() is not None:
            return
        if os.name == "nt":  # encerra também o servidor MCP que ele abriu
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(processo.pid)], capture_output=True,
                           creationflags=SEM_JANELA)
        else:
            processo.terminate()
