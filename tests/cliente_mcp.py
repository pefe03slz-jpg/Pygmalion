"""Cliente MCP mínimo: inicia o servidor como o Antigravity faria e monta a chapa com furo."""
import json
import os
import site
import sys
import time
from pathlib import Path

ADDON = Path(__file__).resolve().parent.parent / "addon" / "Pygmalion"
site.addsitedir(str(ADDON / "vendor"))
sys.path[:0] = [str(Path(__file__).parent), str(ADDON / "vendor")]

import anyio
import mcp_types as tipos
from mcp import StdioServerParameters
from mcp.client import Client


async def montar(passos, pausa=0.0):
    servidor = StdioServerParameters(
        command=sys.executable, args=[str(ADDON / "servidor_mcp.py")], env=dict(os.environ))
    saidas = []
    async with Client(servidor, client_info=tipos.Implementation(name="Antigravity", version="1")) as c:
        ferramentas = [f.name for f in (await c.list_tools()).tools]
        await anyio.sleep(pausa)
        for nome, args in passos:
            r = await c.call_tool(nome, args)
            saidas.append({"erro": bool(r.is_error), "tipos": [b.type for b in r.content], "texto": r.content[0].text})
        await anyio.sleep(pausa)
    return ferramentas, saidas


if __name__ == "__main__":
    from api_falsa import ROTEIRO_CHAPA

    chapa = [(b[0]["name"], json.loads(b[1][0]["partial_json"]))
             for _, blocos in ROTEIRO_CHAPA for b in blocos if b[0]["type"] == "tool_use"]
    pausa = float(sys.argv[1]) if len(sys.argv) > 1 else 0
    print(json.dumps(anyio.run(montar, chapa, pausa)))
