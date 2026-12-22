"""Rode com o Python do FreeCAD: python tests/teste_conversa.py"""
import json
import math
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "addon" / "Pygmalion"))

import FreeCAD as App
from api_falsa import ROTEIRO_CHAPA, ApiFalsa, fala, uso
from pygmalion import config
from pygmalion.ferramentas import Oficina
from pygmalion.motor import conduzir
from pygmalion.provedores.base import ErroProvedor
from pygmalion.provedores.claude import ClaudeProvedor


class Conversa(unittest.TestCase):
    def iniciar(self, roteiro, atraso=0.0):
        self.api = ApiFalsa(roteiro, atraso)
        self.addCleanup(self.api.fechar)
        self.provedor = ClaudeProvedor("chave-de-teste", endereco=self.api.endereco)
        self.provedor._cliente = self.provedor._cliente.with_options(max_retries=0)
        self.oficina, self.parar, self.avisos = Oficina(), threading.Event(), []

    def pedir(self, texto="faz", limite=1.0, avisar=None):
        return conduzir(self.provedor, texto, self.oficina.executar,
                        avisar or (lambda t, **d: self.avisos.append((t, d))), self.parar, limite, pausa=0)

    def test_peca_completa(self):
        self.iniciar(ROTEIRO_CHAPA)
        self.assertEqual(self.pedir(), "pronto")
        doc = self.oficina._doc()
        self.addCleanup(App.closeDocument, doc.Name)
        self.assertAlmostEqual(doc.getObject("Corpo").Shape.Volume, 40000 - math.pi * 360, places=3)
        tipos = [t for t, _ in self.avisos]
        self.assertEqual((tipos.count("etapa"), tipos.count("etapa_ok")), (6, 6))
        self.assertAlmostEqual(sum(d["valor"] for t, d in self.avisos if t == "gasto"), 6 * 0.014, places=6)
        pedido = self.api.pedidos[-1]
        self.assertEqual(pedido["fallbacks"], "default")
        self.assertTrue(all(f["strict"] for f in pedido["tools"]))
        chamados = {b["id"] for m in pedido["messages"] if m["role"] == "assistant"
                    for b in m["content"] if b["type"] == "tool_use"}
        respondidos = {b["tool_use_id"] for m in pedido["messages"] if m["role"] == "user"
                       and isinstance(m["content"], list) for b in m["content"]}
        self.assertEqual(chamados, respondidos)

    def test_erro_volta_para_a_ia(self):
        self.iniciar([("tool_use", [uso("furar", {"nome": "F"})]), ("end_turn", [fala("ok")])])
        self.assertEqual(self.pedir(), "pronto")
        self.assertTrue(self.api.pedidos[1]["messages"][-1]["content"][0]["is_error"])

    def test_limite_de_gasto(self):
        self.iniciar([("tool_use", [uso("verificar_modelo", {})])] * 3)
        self.assertEqual(self.pedir(limite=0.02), "limite")
        self.assertEqual(len(self.api.pedidos), 2)

    def test_parar_no_meio_da_resposta(self):
        self.iniciar([("end_turn", [fala("palavra " * 300)]), ("end_turn", [fala("ok")])], atraso=0.02)
        self.assertEqual(self.pedir(avisar=lambda t, **d: self.parar.set()), "parado")
        self.assertEqual(self.provedor._mensagens, [])
        self.parar.clear()
        self.assertEqual(self.pedir(), "pronto")

    def test_cancelar_de_outra_thread(self):
        self.iniciar([("end_turn", [fala("a b")])], atraso=5)
        def cancelar():
            self.parar.set()
            self.provedor.cancelar()
        relogio = threading.Timer(0.8, cancelar)
        relogio.start()
        import time
        inicio = time.time()
        self.assertEqual(self.pedir(), "parado")
        self.assertLess(time.time() - inicio, 3)

    def test_parar_entre_etapas_responde_tudo(self):
        self.iniciar([("tool_use", [uso("nova_peca", {"nome": "P"}), uso("verificar_modelo", {})])])
        def avisar(tipo, **_):
            if tipo == "etapa_ok":
                self.parar.set()
        self.assertEqual(self.pedir(avisar=avisar), "parado")
        self.addCleanup(App.closeDocument, self.oficina._doc().Name)
        self.assertEqual(len(self.provedor._mensagens[-1]["content"]), 2)

    def test_erros_claros(self):
        for codigo, trecho in ((401, "chave"), (429, "minuto"), (529, "instável")):
            with self.subTest(codigo):
                self.iniciar([codigo])
                with self.assertRaisesRegex(ErroProvedor, trecho):
                    self.pedir()
                self.assertEqual(self.provedor._mensagens, [])

    def test_recusa_e_corte_nao_executam(self):
        for fim in ("refusal", "max_tokens", "schema_enforcement_failed"):
            with self.subTest(fim):
                self.iniciar([(fim, [uso("nova_peca", {"nome": "P"})])])
                with self.assertRaises(ErroProvedor):
                    self.pedir()
                self.assertFalse([t for t, _ in self.avisos if t == "etapa"])


class Env(unittest.TestCase):
    def test_grava_sem_perder_nada(self):
        with tempfile.TemporaryDirectory() as pasta, mock.patch.object(config, "RAIZ", Path(pasta)):
            self.assertEqual(config.ler(), {})
            (Path(pasta) / ".env").write_text("# nota\nOUTRA=1\nANTHROPIC_API_KEY=velha\n", encoding="utf-8")
            config.gravar({config.CHAVES["claude"]: " nova ", config.LIMITE: "0,75"})
            texto = (Path(pasta) / ".env").read_text(encoding="utf-8")
            self.assertEqual(texto, "# nota\nOUTRA=1\nANTHROPIC_API_KEY=nova\nPYGMALION_LIMITE_USD=0,75\n")
            self.assertEqual(config.limite_usd(), 0.75)
            with self.assertRaises(ValueError):
                config.gravar({config.CHAVES["claude"]: "a\nB=2"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
