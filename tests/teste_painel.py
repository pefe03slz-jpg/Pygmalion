"""Painel sem janela. Rode com o Python do FreeCAD: python tests/teste_painel.py"""
import math
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "addon" / "Pygmalion"))

import FreeCAD as App
from PySide import QtWidgets

from api_falsa import PERGUNTAS, PLANO_CHAPA, ROTEIRO_CHAPA, ROTEIRO_COM_PLANO, ApiFalsa, fala, par, uso
from pygmalion import agy, conectar, config, painel
from pygmalion.provedores.claude import ClaudeProvedor

painel.PAUSA = 0
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
CHAPA = 40000 - math.pi * 360
FIM = ("end_turn", [fala("ok")])


class Base(unittest.TestCase):
    ENV = "ANTHROPIC_API_KEY=teste\nPYGMALION_AVISO_PRIVACIDADE=lido-2\n"

    def setUp(self):
        pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(pasta.cleanup)
        (Path(pasta.name) / ".env").write_text(self.ENV)
        for m in (mock.patch.object(config, "RAIZ", Path(pasta.name)),
                  mock.patch.dict(os.environ, PYGMALION_SESSAO=pasta.name),
                  mock.patch.object(agy, "comando", lambda: None),
                  mock.patch.object(conectar, "antigravity_conectado", lambda: False)):
            m.start()
            self.addCleanup(m.stop)
        self.addCleanup(lambda: [App.closeDocument(n) for n in list(App.listDocuments())])

    def iniciar(self, roteiro):
        self.api = ApiFalsa(roteiro)
        self.addCleanup(self.api.fechar)
        self.p = painel.Painel(lambda chave, modelo: ClaudeProvedor(chave, modelo, endereco=self.api.endereco))
        self.addCleanup(self.p.desligar)
        return self.p

    def ate(self, condicao, limite=20):
        fim = time.time() + limite
        while not condicao():
            app.processEvents()
            time.sleep(0.005)
            self.assertLess(time.time(), fim, "demorou demais")

    def pedir(self, texto):
        self.p._entrada.setPlainText(texto)
        self.p._ao_enviar()

    def livre(self):
        self.ate(lambda: not self.p._ocupado)

    @property
    def volume(self):
        return self.p._oficina._volume(self.p._oficina._doc())

    def ultimo_pedido(self):
        return str(self.api.pedidos[-1]["messages"][-1]["content"])


class Privacidade(Base):
    ENV = "ANTHROPIC_API_KEY=teste\n"

    def test_primeiro_uso(self):
        p = self.iniciar([])
        self.assertEqual(p._paginas.currentIndex(), 2)
        p.trocar_modo("mcp")
        self.assertEqual(p._paginas.currentIndex(), 2)
        resposta = p._atender_mcp({"tipo": "ferramenta", "nome": "nova_peca", "args": {"nome": "x"}})
        self.assertTrue(resposta["erro"])
        self.assertEqual(App.listDocuments(), {})
        p._ao_ler_privacidade()
        self.assertEqual(p._paginas.currentIndex(), 0)
        self.assertEqual(self.iniciar([])._paginas.currentIndex(), 0)


class Plano(Base):
    def test_nada_e_montado_sem_aprovar(self):
        p = self.iniciar([ROTEIRO_CHAPA[0], FIM])
        self.pedir("chapa")
        self.livre()
        self.assertEqual(App.listDocuments(), {})
        self.assertIn("propor_plano", self.ultimo_pedido())
        self.assertFalse(p._feitas)

    def test_aprovar_monta_a_peca(self):
        p = self.iniciar([*ROTEIRO_COM_PLANO, FIM, FIM])
        self.pedir("chapa")
        self.livre()
        self.assertEqual((len(self.api.pedidos), App.listDocuments()), (1, {}))
        p._ao_aprovar(False)
        self.livre()
        self.assertAlmostEqual(self.volume, CHAPA, places=3)
        self.assertIsNone(p._cartao)
        self.pedir("outra coisa")
        self.assertFalse(p._plano_aprovado)
        self.livre()

    def test_digitar_vale_como_aprovar_ou_mudar(self):
        proposta = ROTEIRO_COM_PLANO[0]
        p = self.iniciar([proposta, proposta, FIM])
        self.pedir("chapa")
        self.livre()
        self.pedir("faz com 5 mm de espessura")
        self.assertFalse(p._plano_aprovado)
        self.livre()
        self.assertIsNotNone(p._cartao)
        self.pedir("Pode montar!")
        self.assertTrue(p._plano_aprovado)
        self.livre()
        self.assertIn("Plano aprovado", self.ultimo_pedido())

    def test_mudar_medida_dispensa_plano(self):
        mudar = ("tool_use", [uso("definir_parametros", {"parametros": [par("diametro_furo", "20", "")]})])
        furar = ("tool_use", [uso("furar", {
            "nome": "Outro", "plano": "XY", "deslocamento": "0", "centros": [{"x": "30", "y": "0"}],
            "diametro": "5", "passante": True})])
        p = self.iniciar([*ROTEIRO_COM_PLANO, mudar, furar, FIM])
        self.pedir("chapa")
        self.livre()
        p._ao_aprovar(False)
        self.livre()
        self.pedir("furo de 20")
        self.livre()
        self.assertAlmostEqual(self.volume, 40000 - math.pi * 1000, places=3)
        self.assertIn("Falta a aprovação", self.ultimo_pedido())

    def test_perguntas(self):
        p = self.iniciar([("tool_use", [uso("perguntar_medidas", PERGUNTAS)]), FIM])
        self.pedir("suporte")
        self.livre()
        p._cartao._campos[0][1].setText("15 mm")
        p._ao_responder(p._cartao.respostas())
        self.livre()
        self.assertIn("borda? 15 mm", self.ultimo_pedido())
        self.assertIn("furos? M6, furo de 6,6 mm", self.ultimo_pedido())

    def test_argumentos_ruins(self):
        p = self.iniciar([])
        for nome, args in (("propor_plano", {}), ("propor_plano", {"etapas": ["a"], "medidas": [1]}),
                           ("perguntar_medidas", {"perguntas": []}), ("perguntar_medidas", {"perguntas": ["a"]})):
            tarefa = {"nome": nome, "args": args, "pronta": threading.Event()}
            p._ao_executar(tarefa)
            self.assertIsInstance(tarefa["erro"], painel.ErroFerramenta)
            self.assertIsNone(p._cartao)


class PorEtapa(Base):
    def comecar(self):
        p = self.iniciar([*ROTEIRO_COM_PLANO, FIM])
        self.pedir("chapa")
        self.livre()
        p._ao_aprovar(True)
        self.ate(lambda: p._esperando)
        return p

    def test_fazer_uma_e_depois_todas(self):
        p = self.comecar()
        self.assertEqual(App.listDocuments(), {})
        p._ao_confirmar("fazer")
        self.ate(lambda: p._esperando)
        self.assertEqual(p._esperando["nome"], "definir_parametros")
        p._ao_confirmar("todas")
        self.livre()
        self.assertAlmostEqual(self.volume, CHAPA, places=3)

    def test_nao_fazer(self):
        p = self.comecar()
        p._ao_confirmar("nao")
        self.ate(lambda: p._esperando or not p._ocupado)
        self.assertEqual(App.listDocuments(), {})
        p._ao_botao()
        self.livre()

    def test_parar_solta_a_espera(self):
        p = self.comecar()
        p._ao_botao()
        self.livre()
        self.assertIsNone(p._esperando)
        self.assertTrue(p._interrompido)


class Desfazer(Base):
    def montar(self, *extra):
        p = self.iniciar([*ROTEIRO_COM_PLANO, *extra])
        self.pedir("chapa")
        self.livre()
        p._ao_aprovar(False)
        self.livre()
        return p

    def test_volta_etapa_por_etapa(self):
        p = self.montar(FIM)
        self.assertEqual(len(p._feitas), 4)
        p._ao_desfazer()
        self.assertAlmostEqual(self.volume, 40000, places=3)
        p._ao_desfazer()
        self.assertEqual(self.volume, 0)
        self.pedir("e agora")
        self.livre()
        self.assertIn("O usuário desfez", self.ultimo_pedido())
        p._ao_desfazer()
        p._ao_desfazer()
        self.assertEqual(p._feitas, [])
        p._ao_desfazer()

    def test_botao_exportar(self):
        p = self.montar()
        with tempfile.TemporaryDirectory() as pasta:
            destino = str(Path(pasta) / "minha")
            with mock.patch.object(QtWidgets.QFileDialog, "getSaveFileName", lambda *a: (destino, "STL (*.stl)")):
                p._ao_exportar()
            self.assertTrue(Path(destino + ".stl").is_file())
        self.assertFalse(p._conferencia._extra.isHidden())
        for _ in range(2):
            p._ao_desfazer()
        self.assertTrue(p._conferencia._extra.isHidden())  # sem volume, nada a exportar

    def test_respeita_mudanca_feita_a_mao(self):
        p = self.montar()
        doc = p._oficina._doc()
        doc.openTransaction("Minha mudança")
        doc.addObject("App::FeaturePython", "Meu")
        doc.commitTransaction()
        p._ao_desfazer()
        self.assertIsNotNone(doc.getObject("Meu"))
        self.assertEqual(len(p._feitas), 4)
        doc.undo()
        doc.undo()  # o usuário desfez o furo com Ctrl+Z
        doc.recompute()
        p._ao_desfazer()
        self.assertEqual(len(p._feitas), 3)
        self.assertAlmostEqual(self.volume, 40000, places=3)

    def test_peca_fechada_e_conversa_nova(self):
        p = self.montar()
        App.closeDocument(p._oficina._doc().Name)
        p._ao_desfazer()
        self.assertEqual(p._feitas, [])
        p.nova_conversa()


class PecaDaTela(Base):
    def test_pedido_vale_para_a_peca_da_tela(self):
        mover = ("tool_use", [uso("posicionar", {"objetos": ["Bloco"], "x": "5", "y": "0", "z": "0"})])
        p = self.iniciar([*ROTEIRO_COM_PLANO, mover, ROTEIRO_COM_PLANO[0], mover, FIM])
        self.pedir("chapa")
        self.livre()
        p._ao_aprovar(False)
        self.livre()
        doc = App.newDocument("Antiga")
        bloco = doc.addObject("Part::Box", "Bloco")
        doc.recompute()
        App.setActiveDocument(doc.Name)
        p._mostrar_peca()
        self.assertEqual(p._rotulos_peca[0].text(), "Peça na tela: Antiga")
        self.pedir("move o bloco")
        self.livre()
        self.assertIn("Bloco: Box", str(self.api.pedidos[-2]["messages"][-1]["content"]))
        self.assertEqual(bloco.Placement.Base.x, 0)  # mover também precisa de plano
        p._ao_aprovar(False)
        self.livre()
        self.assertEqual(bloco.Placement.Base.x, 5)
        self.assertEqual(len(p._feitas), 1)
        p._ao_desfazer()
        self.assertEqual(bloco.Placement.Base.x, 0)

    def test_edicao_aberta_segura_o_pedido(self):
        p = self.iniciar([])
        with mock.patch.object(painel.Oficina, "em_edicao", staticmethod(lambda: True)):
            self.pedir("chapa")
        self.assertEqual((p._entrada.toPlainText(), self.api.pedidos), ("chapa", []))


class DeFora(Base):
    def pedir_de_fora(self, nome, args):
        saida = []
        threading.Thread(target=lambda: saida.append(
            self.p._atender_mcp({"tipo": "ferramenta", "nome": nome, "args": args})), daemon=True).start()
        self.ate(lambda: saida)
        app.processEvents()
        return saida[0]

    def test_plano_por_outro_aplicativo(self):
        p = self.iniciar([])
        p.trocar_modo("mcp")
        self.assertTrue(self.pedir_de_fora("nova_peca", {"nome": "x"})["erro"])
        self.assertIn("na sua conversa", self.pedir_de_fora("perguntar_medidas", PERGUNTAS)["texto"])
        self.assertIn("Montar", self.pedir_de_fora("propor_plano", PLANO_CHAPA)["texto"])
        self.assertIn("espera a aprovação", self.pedir_de_fora("nova_peca", {"nome": "x"})["texto"])
        p._ao_aprovar(False)
        self.assertNotIn("erro", self.pedir_de_fora("nova_peca", {"nome": "x"}))
        self.assertTrue(self.pedir_de_fora("nova_peca", {"nome": "y"})["erro"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
