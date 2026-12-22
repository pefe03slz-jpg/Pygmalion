"""Servidor MCP do Pygmalion. Quem o inicia é o Antigravity ou o Claude Code."""
import site
import sys
import threading
import time
from pathlib import Path

PASTA = Path(__file__).resolve().parent
site.addsitedir(str(PASTA / "vendor"))
sys.path[:0] = [str(PASTA), str(PASTA / "vendor")]  # à frente das versões antigas do FreeCAD

import anyio
import mcp_types as tipos
from pygmalion.esquemas import ESQUEMAS
from pygmalion.instrucoes import INSTRUCOES_MCP
from pygmalion.ponte import ErroPonte, chamar
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

cliente = {"nome": ""}


def _anotar_cliente(ctx):
    try:
        info = ctx.session.client_params.client_info
        cliente["nome"] = str(info.title or info.name)[:40]
    except AttributeError:
        pass


async def listar(ctx, _params):
    _anotar_cliente(ctx)
    return tipos.ListToolsResult(tools=[
        tipos.Tool(name=e["name"], description=e["description"], input_schema=e["input_schema"]) for e in ESQUEMAS])


async def executar(ctx, params):
    _anotar_cliente(ctx)
    pedido = {"tipo": "ferramenta", "cliente": cliente["nome"], "nome": params.name, "args": params.arguments or {}}
    try:
        saida = await anyio.to_thread.run_sync(chamar, pedido)
    except ErroPonte as erro:
        saida = {"texto": str(erro), "erro": True}
    conteudo = [tipos.TextContent(type="text", text=saida["texto"])]
    if saida.get("imagem"):
        conteudo.append(tipos.ImageContent(type="image", data=saida["imagem"], mime_type="image/png"))
    return tipos.CallToolResult(content=conteudo, is_error=bool(saida.get("erro")))


def _avisar_presenca():
    """Mantém o painel sabendo que há alguém conectado."""
    while True:
        try:
            chamar({"tipo": "presenca", "cliente": cliente["nome"]}, espera=5)
        except ErroPonte:
            pass
        time.sleep(3)


async def principal():
    threading.Thread(target=_avisar_presenca, daemon=True).start()
    servidor = Server(
        "pygmalion", version="0.1.0", instructions=INSTRUCOES_MCP, on_list_tools=listar, on_call_tool=executar)
    async with stdio_server() as (leitura, escrita):
        await servidor.run(leitura, escrita, servidor.create_initialization_options())


if __name__ == "__main__":
    anyio.run(principal)
