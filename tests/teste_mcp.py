"""MCP, OpenCode e conexão. Rode com o Python do FreeCAD: python tests/teste_mcp.py"""
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import cliente_mcp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "addon" / "Pygmalion"))

import anyio
from pygmalion import agy, claude_code, conectar, ponte, terminal
from pygmalion.motor import conduzir
from pygmalion.provedores.base import ErroProvedor, Resultado
from pygmalion.provedores.opencode import OpenCodeProvedor


class Mcp(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        ambiente = mock.patch.dict(os.environ, PYGMALION_SESSAO=self.pasta.name)
        ambiente.start()
        self.addCleanup(ambiente.stop)

    def test_ida_e_volta(self):
        recebidos = []

        def atender(d):
            recebidos.append(d)
            return {"texto": "não deu", "erro": True} if d.get("nome") == "furar" else {"texto": "ok", "imagem": "aGk="}

        p = ponte.Ponte(atender)
        self.addCleanup(p.fechar)
        nomes, saidas = anyio.run(cliente_mcp.montar, [("nova_peca", {"nome": "Peça ç"}), ("furar", {})])
        self.assertIn("definir_parametros", nomes)
        self.assertEqual([s["erro"] for s in saidas], [False, True])
        self.assertEqual(saidas[0]["tipos"], ["text", "image"])
        chamadas = [d for d in recebidos if d["tipo"] == "ferramenta"]
        self.assertEqual(chamadas[0]["args"], {"nome": "Peça ç"})
        self.assertEqual(chamadas[0]["cliente"], "Antigravity")
        self.assertNotIn("codigo", chamadas[0])

    def test_painel_fechado(self):
        _, saidas = anyio.run(cliente_mcp.montar, [("verificar_modelo", {})])
        self.assertTrue(saidas[0]["erro"])
        self.assertIn("abrir o FreeCAD", saidas[0]["texto"])

    def test_codigo_errado_e_ignorado(self):
        recebidos = []
        p = ponte.Ponte(lambda d: recebidos.append(d) or {})
        porta = json.loads(ponte.arquivo_sessao().read_text())["porta"]
        for mensagem in (b'{"codigo":"x","tipo":"ferramenta"}\n', b"lixo\n", b"[]\n"):
            with socket.create_connection(("127.0.0.1", porta), timeout=3) as s:
                s.sendall(mensagem)
                self.assertEqual(s.recv(10), b"")
        self.assertEqual(recebidos, [])
        p.fechar()
        self.assertFalse(ponte.arquivo_sessao().exists())


class Antigravity(unittest.TestCase):
    def test_preserva_a_configuracao(self):
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "config" / "mcp_config.json"
            with mock.patch.object(conectar, "arquivo_antigravity", lambda: arquivo), \
                    mock.patch.object(conectar, "comando", lambda: ["py", "srv"]):
                conectar.conectar_antigravity()
                self.assertEqual(json.loads(arquivo.read_text())["mcpServers"]["pygmalion"]["args"], ["srv"])
                arquivo.write_text("")  # é assim que o Antigravity cria o arquivo
                conectar.conectar_antigravity()
                arquivo.write_text('{"outro": 1, "mcpServers": {"x": {"command": "y"}}}')
                conectar.conectar_antigravity()
                dados = json.loads(arquivo.read_text())
                self.assertEqual((dados["outro"], set(dados["mcpServers"])), (1, {"x", "pygmalion"}))
                self.assertIn("já estava", conectar.conectar_antigravity())
                arquivo.write_text("{quebrado")
                with self.assertRaises(conectar.ErroConexao):
                    conectar.conectar_antigravity()
                self.assertEqual(arquivo.read_text(), "{quebrado")


AGY_FALSO = """
import json, sys, time
args = sys.argv[1:]
texto = next(a[8:] for a in args if a.startswith("--print="))
def sai(d): print(json.dumps(d), flush=True)
sai({"event": "init", "conversation_id": "c1"})
print("linha solta", flush=True)
if texto == "demora": time.sleep(30)
if texto == "quebra": sys.stderr.write("sem login"); sys.exit(1)
sai({"event": "step_update", "step_update": {"step_type": "agent_response", "state": "DONE", "text_delta": json.dumps(args)}})
sai({"event": "result", "conversation_id": "c1", "result": {"status": "SUCCESS", "response": "x"}})
"""


class Agy(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(pasta.cleanup)
        falso = Path(pasta.name) / "agy.py"
        falso.write_text(AGY_FALSO)
        for m in (mock.patch.dict(os.environ, PYGMALION_SESSAO=pasta.name),
                  mock.patch.object(agy, "comando", lambda: [sys.executable, str(falso)])):
            m.start()
            self.addCleanup(m.stop)

    def test_continua_a_conversa_com_permissao_restrita(self):
        c, textos = agy.Conversa(), []
        self.assertEqual(c.pedir("--faz isso", "", "", textos.append), "pronto")
        self.assertEqual(c.pedir("e isso", "m1", "low", textos.append), "pronto")
        a, b = (json.loads(t) for t in textos if t.strip())
        self.assertIn("--print=--faz isso", a)
        self.assertNotIn("--conversation", a)
        self.assertEqual(b[b.index("--conversation") + 1], "c1")
        self.assertEqual((b[b.index("--model") + 1], b[b.index("--effort") + 1]), ("m1", "low"))
        self.assertNotIn("--effort", a)
        regras = json.loads(a[a.index("--settings") + 1])["permissions"]
        self.assertEqual(regras["allow"], ["mcp(pygmalion/*)"])
        self.assertNotIn("--dangerously-skip-permissions", a)

    def test_niveis_viram_um_modelo_so(self):
        saida = ("Fetching available models...\ngemini-4-neon-high\tGemini Neon (High)\ngemini-4-neon-low\tGemini Neon (Low)\n"
                 "gemini-pro-orchestrator\tOrchestrator (Carbon)\n")
        with mock.patch.object(agy.subprocess, "run", return_value=mock.Mock(stdout=saida)):
            self.assertEqual(agy.modelos(), [
                terminal.Modelo("gemini-4-neon", "Gemini Neon", ("low", "high")),
                terminal.Modelo("gemini-pro-orchestrator", "Orchestrator (Carbon)")])

    def test_parar(self):
        c = agy.Conversa()
        threading.Timer(1, c.parar).start()
        self.assertEqual(c.pedir("demora", "", "", print), "parado")

    def test_falha_explica(self):
        with self.assertRaisesRegex(terminal.ErroTerminal, "sem login"):
            agy.Conversa().pedir("quebra", "", "", print)


CLAUDE_FALSO = """
import json, sys, time
args, texto = sys.argv[1:], sys.stdin.buffer.read().decode("utf-8")
def sai(d): print(json.dumps(d), flush=True)
sai({"type": "system", "subtype": "init", "session_id": "s1"})
if texto == "demora": time.sleep(30)
if texto == "login":
    sai({"type": "result", "subtype": "success", "is_error": True, "result": "Not logged in · Please run /login"}); sys.exit(1)
if texto != "mudo":
    sai({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": json.dumps([texto, args])}}})
    sai({"type": "stream_event", "event": {"type": "content_block_stop"}})
sai({"type": "result", "subtype": "success", "is_error": False, "session_id": "s1", "result": "x"})
"""


class ClaudeCode(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(pasta.cleanup)
        falso = Path(pasta.name) / "claude.py"
        falso.write_text(CLAUDE_FALSO, encoding="utf-8")
        for m in (mock.patch.dict(os.environ, PYGMALION_SESSAO=pasta.name),
                  mock.patch.object(conectar, "comando", lambda: ["py", "srv"]),
                  mock.patch.object(claude_code, "comando", lambda: [sys.executable, str(falso)])):
            m.start()
            self.addCleanup(m.stop)

    def test_continua_a_conversa_so_com_o_pygmalion(self):
        c, textos = claude_code.Conversa(), []
        self.assertEqual(c.pedir('--faz "ação"', "", "", textos.append), "pronto")
        self.assertEqual(c.pedir("e isso", "opus", "xhigh", textos.append), "pronto")
        (texto, a), (_, b) = (json.loads(t) for t in textos if t.strip())
        self.assertEqual(texto, '--faz "ação"')
        self.assertNotIn("--resume", a)
        self.assertEqual(b[b.index("--resume") + 1], "s1")
        self.assertEqual((b[b.index("--model") + 1], b[b.index("--effort") + 1]), ("opus", "xhigh"))
        self.assertNotIn("--effort", a)
        self.assertEqual(a[a.index("--tools") + 1], "")  # sem comandos nem arquivos
        self.assertEqual(a[a.index("--allowedTools") + 1], "mcp__pygmalion")
        self.assertIn("--strict-mcp-config", a)
        ligacao = json.loads(Path(a[a.index("--mcp-config") + 1]).read_text(encoding="utf-8"))
        self.assertEqual(ligacao, {"mcpServers": {"pygmalion": {"command": "py", "args": ["srv"]}}})

    def test_resposta_sem_texto_parcial(self):
        textos = []
        claude_code.Conversa().pedir("mudo", "", "", textos.append)
        self.assertEqual(textos, ["x"])

    def test_parar(self):
        c = claude_code.Conversa()
        threading.Timer(1, c.parar).start()
        self.assertEqual(c.pedir("demora", "", "", print), "parado")

    def test_sem_login_explica(self):
        with self.assertRaisesRegex(terminal.ErroTerminal, "sem login"):
            claude_code.Conversa().pedir("login", "", "", print)


class OpenCode(unittest.TestCase):
    def iniciar(self, roteiro):
        pedidos = self.pedidos = []

        class T(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                pedidos.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                passo = roteiro.pop(0)
                corpo = json.dumps({"error": {"message": "falhou"}}) if isinstance(passo, int) else "".join(
                    f"data: {json.dumps(p, ensure_ascii=False)}\n\n" for p in passo) + "data: [DONE]\n\n"
                self.send_response(passo if isinstance(passo, int) else 200)
                self.end_headers()
                self.wfile.write(corpo.encode())

        s = ThreadingHTTPServer(("127.0.0.1", 0), T)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        return OpenCodeProvedor("k", "kimi-k3.1-pro", f"http://127.0.0.1:{s.server_port}")

    @staticmethod
    def parte(delta, fim=None):
        return {"choices": [{"index": 0, "delta": delta, "finish_reason": fim}]}

    def chamada(self, *pedacos):
        partes = [self.parte({"reasoning_content": "hm"})]
        partes.append(self.parte({"tool_calls": [{"index": 0, "id": "c1", "function": {
            "name": "nova_peca", "arguments": pedacos[0]}}]}))
        partes += [self.parte({"tool_calls": [{"index": 0, "function": {"arguments": p}}]}) for p in pedacos[1:]]
        uso = {"prompt_tokens": 1000, "completion_tokens": 100, "prompt_tokens_details": {"cached_tokens": 500}}
        return [*partes, self.parte({}, "tool_calls"), {"choices": [], "usage": uso}]

    def pedir(self, provedor):
        self.avisos, self.executadas = [], []

        def executar(nome, args):
            self.executadas.append((nome, args))
            return {"texto": "ok", "imagem": "aGk="}

        return conduzir(provedor, "faz", executar, lambda t, **d: self.avisos.append((t, d)),
                        threading.Event(), 1, pausa=0)

    def test_conversa(self):
        fim = [self.parte({"content": "Pronto, peça"}), self.parte({}, "stop")]
        provedor = self.iniciar([self.chamada('{"no', 'me": "Peça"}'), fim])
        self.assertEqual(self.pedir(provedor), "pronto")
        self.assertEqual(self.executadas, [("nova_peca", {"nome": "Peça"})])
        papeis = [m["role"] for m in self.pedidos[1]["messages"]]
        self.assertEqual(papeis, ["system", "user", "assistant", "tool", "user"])
        self.assertEqual(self.pedidos[1]["messages"][2]["reasoning_content"], "hm")
        self.assertIn("Pronto, peça", "".join(d.get("texto", "") for _, d in self.avisos))
        self.assertAlmostEqual(self.avisos[-1][1]["valor"] + sum(
            d["valor"] for t, d in self.avisos[:-1] if t == "gasto"), (500 * 2 + 500 * 0.2 + 100 * 10) / 1e6)

    def test_argumentos_quebrados_nao_derrubam(self):
        provedor = self.iniciar([self.chamada('{"nome": '), [self.parte({"content": "ok"}, "stop")]])
        self.assertEqual(self.pedir(provedor), "pronto")
        self.assertEqual(self.executadas, [("nova_peca", {})])

    def test_modelo_sem_visao_nao_recebe_imagem(self):
        provedor = self.iniciar([])
        provedor.modelo = "glm-5.3"
        provedor.adicionar_resultados([Resultado("c", "ok", imagem="aGk=")])
        self.assertEqual(provedor._mensagens[-1]["role"], "tool")

    def test_erros(self):
        for codigo, trecho in ((401, "chave"), (402, "créditos"), (429, "minuto"), (503, "instável")):
            with self.subTest(codigo), self.assertRaisesRegex(ErroProvedor, trecho):
                self.pedir(self.iniciar([codigo]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
