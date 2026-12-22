"""Liga o servidor MCP ao painel, só dentro deste computador.

O painel escuta numa porta local e publica porta e código secreto num arquivo do
usuário. Cada mensagem é uma linha JSON com esse código.
"""
import hmac
import json
import os
import secrets
import socket
import socketserver
import threading
from pathlib import Path

LIMITE_MENSAGEM = 1_000_000


def arquivo_sessao():
    pasta = os.environ.get("PYGMALION_SESSAO")  # usado nos testes
    base = Path(pasta) if pasta else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Pygmalion"
    return base / "sessao.json"


class ErroPonte(Exception):
    pass


def chamar(dados, espera=170):
    """Lado do servidor MCP: manda um pedido ao painel e devolve a resposta."""
    try:
        sessao = json.loads(arquivo_sessao().read_text(encoding="utf-8"))
        with socket.create_connection(("127.0.0.1", sessao["porta"]), timeout=3) as conexao:
            conexao.settimeout(espera)
            conexao.sendall(json.dumps({**dados, "codigo": sessao["codigo"]}).encode() + b"\n")
            with conexao.makefile("rb") as leitura:
                linha = leitura.readline()
        if linha:
            return json.loads(linha)
    except (OSError, ValueError, KeyError):
        pass
    raise ErroPonte(
        "O painel Pygmalion não respondeu. Peça ao usuário para abrir o FreeCAD e clicar em "
        "Pygmalion > Antigravity (MCP), no menu do topo.")


class Ponte:
    """Lado do painel. `atender(dados) -> dict` roda em outra thread."""

    def __init__(self, atender):
        self._codigo = secrets.token_urlsafe(32)
        ponte = self

        class Tratador(socketserver.StreamRequestHandler):
            timeout = 10

            def handle(self):
                try:
                    dados = json.loads(self.rfile.readline(LIMITE_MENSAGEM))
                    codigo = dados.pop("codigo", "")
                    if not hmac.compare_digest(str(codigo).encode(), ponte._codigo.encode()):
                        return
                    self.wfile.write(json.dumps(atender(dados)).encode() + b"\n")
                except (OSError, ValueError, AttributeError, TypeError):
                    pass  # conexão perdida ou mensagem que não é nossa

        class Servidor(socketserver.ThreadingTCPServer):
            daemon_threads = True

        self._servidor = Servidor(("127.0.0.1", 0), Tratador)
        threading.Thread(target=self._servidor.serve_forever, daemon=True).start()
        arquivo = arquivo_sessao()
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(
            json.dumps({"porta": self._servidor.server_address[1], "codigo": self._codigo}), encoding="utf-8")

    def fechar(self):
        self._servidor.shutdown()
        self._servidor.server_close()
        try:
            arquivo = arquivo_sessao()
            if json.loads(arquivo.read_text(encoding="utf-8")).get("codigo") == self._codigo:
                arquivo.unlink()
        except (OSError, ValueError):
            pass
