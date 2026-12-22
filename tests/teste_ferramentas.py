"""Rode com o Python do FreeCAD: python tests/teste_ferramentas.py"""
import math
import sys
import unittest
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "addon" / "Pygmalion"))

import FreeCAD as App
from pygmalion import ferramentas
from pygmalion.expressoes import ErroMedida, traduzir
from pygmalion.ferramentas import ErroFerramenta, Oficina


def par(nome, valor, unidade="mm"):
    return {"nome": nome, "valor": valor, "unidade": unidade, "descricao": ""}


class Medidas(unittest.TestCase):
    P = {"largura": (50.0, 1), "quantidade": (4.0, 0)}

    def test_valores(self):
        for texto, esperado in (("12", 12), ("largura/2 - 10", 15), ("-largura", -50),
                                ("largura / quantidade + 1,5", 14), ("2*(largura+1)", 102)):
            self.assertAlmostEqual(traduzir(texto, self.P)[1], esperado)

    def test_recusas(self):
        for texto in ("", "abc", "largura*largura", "quantidade + largura", "1/0", "largura**2",
                      "__import__('os')", "largura.x", "f(1)", "True"):
            with self.assertRaises(ErroMedida, msg=texto):
                traduzir(texto, self.P)


class Pecas(unittest.TestCase):
    def setUp(self):
        self.o = Oficina()
        self.o.executar("nova_peca", {"nome": "Peça de teste"})
        self.doc = self.o._doc()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    @property
    def forma(self):
        return self.doc.getObject("Corpo").Shape

    def chapa(self):
        self.o.executar("definir_parametros", {"parametros": [
            par("comprimento", "80"), par("largura", "50"), par("espessura", "10"), par("diametro_furo", "12")]})
        self.o.executar("criar_esboco", {"nome": "Base", "plano": "XY", "deslocamento": "0", "retangulos": [
            {"centro_x": "0", "centro_y": "0", "largura": "comprimento", "altura": "largura"}]})
        self.o.executar("extrudar", {
            "nome": "Chapa", "esboco": "Base", "comprimento": "espessura", "sentido": "normal"})

    def furo(self, **extra):
        return self.o.executar("furar", {
            "nome": "Furo", "plano": "XY", "deslocamento": "0", "centros": [{"x": "0", "y": "0"}],
            "diametro": "diametro_furo", "passante": True, **extra})

    def test_chapa_com_furo_recalcula(self):
        self.chapa()
        self.furo()
        self.assertAlmostEqual(self.forma.Volume, 40000 - math.pi * 36 * 10, places=3)
        self.o.executar("definir_parametros", {"parametros": [
            par("comprimento", "120"), par("diametro_furo", "20")]})
        self.assertAlmostEqual(self.forma.Volume, 60000 - math.pi * 100 * 10, places=3)
        self.assertIn("120 x 50 x 10", self.o.executar("verificar_modelo", {})["texto"])

    def test_furos_nos_cantos_acompanham(self):
        self.chapa()
        x, y = "comprimento/2 - 10", "largura/2 - 10"
        self.furo(diametro="5", centros=[
            {"x": x, "y": y}, {"x": f"-({x})", "y": y}, {"x": x, "y": f"-({y})"}, {"x": f"-({x})", "y": f"-({y})"}])
        self.assertAlmostEqual(self.forma.Volume, 40000 - 4 * math.pi * 6.25 * 10, places=3)
        self.o.executar("definir_parametros", {"parametros": [par("comprimento", "100")]})
        self.assertAlmostEqual(self.forma.Volume, 50000 - 4 * math.pi * 6.25 * 10, places=3)
        eixos = {round(f.Surface.Center.x, 3) for f in self.forma.Faces if "Cylinder" in f.Surface.TypeId}
        self.assertEqual(eixos, {-40.0, 40.0})

    def test_conta_os_furos(self):
        self.chapa()
        with self.assertRaisesRegex(ErroFerramenta, "1 de 3 furos.*X 500"):
            self.furo(centros=[{"x": x, "y": "0"} for x in ("-20", "20", "500")])
        with self.assertRaisesRegex(ErroFerramenta, "repetidos"):
            self.furo(centros=[{"x": "0", "y": "0"}, {"x": "0", "y": "0"}])
        with self.assertRaisesRegex(ErroFerramenta, "não pegam material"):
            self.furo(deslocamento="espessura", passante=False, profundidade="4", sentido="normal")
        self.assertAlmostEqual(self.forma.Volume, 40000, places=3)
        self.assertIn("2 furos conferidos", self.furo(
            centros=[{"x": "-20", "y": "0"}, {"x": "20", "y": "0"}])["resumo"])
        self.furo(nome="Rebaixo", diametro="18", deslocamento="espessura", passante=False, profundidade="3",
                  centros=[{"x": "20", "y": "0"}])
        self.assertIn("Furos: 3.", self.o.executar("verificar_modelo", {})["texto"])

    def test_mudar_medida_nao_perde_furo(self):
        self.chapa()
        self.furo(centros=[{"x": "-30", "y": "0"}, {"x": "30", "y": "0"}])
        with self.assertRaisesRegex(ErroFerramenta, "ficam fora da peça"):
            self.o.executar("definir_parametros", {"parametros": [par("comprimento", "40")]})
        self.assertAlmostEqual(self.forma.BoundBox.XLength, 80, places=3)

    def test_furo_em_outros_planos(self):
        self.chapa()
        self.furo(plano="XZ", diametro="4", centros=[{"x": "0", "y": "espessura/2"}])
        self.furo(nome="Lado", plano="YZ", diametro="4", deslocamento="comprimento/2", passante=False,
                  profundidade="6", centros=[{"x": "0", "y": "espessura/2"}])
        with self.assertRaisesRegex(ErroFerramenta, "não pegam material"):
            self.furo(plano="XZ", diametro="4", centros=[{"x": "0", "y": "30"}])

    def tirou(self, bruto=40000):
        return bruto - self.forma.Volume

    def medida(self, nome, valor, unidade="mm"):
        self.o.executar("definir_parametros", {"parametros": [par(nome, valor, unidade)]})

    def bordas(self, medida="3", tipo="filete", direcao="z", lado="qualquer", **extra):
        return self.o.executar("acabar_bordas", {
            "nome": f"Acabamento {tipo}", "tipo": tipo, "medida": medida, "direcao": direcao, "lado": lado, **extra})

    def test_rebaixos(self):
        self.chapa()
        cilindrico = {"tipo": "cilindrico", "diametro": "11", "profundidade": "6"}
        self.furo(deslocamento="espessura", diametro="6", rebaixo=cilindrico, centros=[
            {"x": "-20", "y": "0"}, {"x": "20", "y": "0"}])
        um = math.pi * (9 * 4 + 30.25 * 6)
        self.assertAlmostEqual(self.tirou(), 2 * um, places=3)
        self.furo(nome="Conico", diametro="6", sentido="normal", rebaixo={"tipo": "conico", "diametro": "12"})
        cone = math.pi * 3 / 3 * (36 + 18 + 9) + math.pi * 9 * 7
        self.assertAlmostEqual(self.tirou(), 2 * um + cone, places=3)
        self.medida("espessura", "12")
        self.assertAlmostEqual(self.tirou(48000), 2 * um + cone + 3 * math.pi * 9 * 2, places=3)
        self.assertIn("Furos: 3.", self.o.executar("verificar_modelo", {})["texto"])
        volume = self.forma.Volume
        for extra in ({"deslocamento": "0"}, {"deslocamento": "espessura+2"},
                      {"rebaixo": {**cilindrico, "profundidade": "12"}}, {"rebaixo": {**cilindrico, "diametro": "5"}},
                      {"rebaixo": {"tipo": "cilindrico", "diametro": "11"}}):
            with self.subTest(extra), self.assertRaises(ErroFerramenta):
                self.furo(**{"deslocamento": "espessura", "diametro": "6", "rebaixo": cilindrico,
                             "centros": [{"x": "0", "y": "15"}], **extra})
            self.assertAlmostEqual(self.forma.Volume, volume, places=3)

    def test_repetir(self):
        self.chapa()
        self.medida("furos", "4", "sem_unidade")
        self.furo(diametro="5", centros=[{"x": "15", "y": "0"}])
        um = math.pi * 62.5
        r = self.o.executar("repetir", {
            "nome": "Volta", "etapas": ["Furo"], "tipo": "circular", "eixo": "Z", "quantidade": "furos"})
        self.assertIn("3 furos a mais", r["resumo"])
        self.assertAlmostEqual(self.tirou(), 4 * um, places=3)
        self.medida("furos", "6", "sem_unidade")
        self.assertAlmostEqual(self.tirou(), 6 * um, places=3)
        self.furo(nome="Canto", diametro="5", centros=[{"x": "-30", "y": "20"}])
        linha = {"nome": "Fila", "etapas": ["Canto"], "tipo": "linear", "eixo": "X", "quantidade": "3",
                 "espacamento": "20"}
        for ruim in ({"sentido": "contrario"}, {"quantidade": "2.5"}, {"quantidade": "1"}, {"etapas": ["Base"]},
                     {"etapas": []}, {"eixo": "Z"}, {"espacamento": None}, {"quantidade": "9"}):
            with self.subTest(ruim), self.assertRaises(ErroFerramenta):
                self.o.executar("repetir", {**linha, **ruim})
        self.o.executar("repetir", linha)
        self.assertAlmostEqual(self.tirou(), 9 * um, places=3)
        self.o.executar("repetir", {"nome": "Espelho", "etapas": ["Canto"], "tipo": "espelho", "eixo": "Y"})
        self.assertAlmostEqual(self.tirou(), 10 * um, places=3)
        self.assertIn("Furos: 10.", self.o.executar("verificar_modelo", {})["texto"])
        with self.assertRaisesRegex(ErroFerramenta, "fora da peça"):
            self.medida("comprimento", "40")

    def test_acabamentos_acompanham_a_peca(self):
        self.chapa()
        self.medida("raio", "4")
        self.furo()
        canto, furo = lambda r: (4 - math.pi) * r * r, math.pi * 36
        self.assertIn("4 bordas", self.bordas("raio")["resumo"])
        self.assertAlmostEqual(self.tirou(), (canto(4) + furo) * 10, places=3)
        r = self.bordas("1", "chanfro", "circular", "topo", perto_de=[{"x": "diametro_furo/2", "y": "0", "z": "espessura"}])
        self.assertIn("1 borda.", r["resumo"])
        chanfro = math.pi / 3 * (49 + 42 + 36) - furo
        self.assertAlmostEqual(self.tirou(), (canto(4) + furo) * 10 + chanfro, places=3)
        for c, e, raio in (("120", "10", "4"), ("60", "15", "6"), ("80", "10", "4")):
            self.o.executar("definir_parametros", {"parametros": [
                par("comprimento", c), par("espessura", e), par("raio", raio)]})
            bruto = float(c) * 50 * float(e)
            self.assertAlmostEqual(
                self.tirou(bruto), (canto(float(raio)) + furo) * float(e) + chanfro, places=3)
        volume = self.forma.Volume
        for ruim in ({"medida": "40"}, {"direcao": "x", "lado": "direita"}, {"medida": "0"}, {"lado": "nada"},
                     {"direcao": "circular", "perto_de": [{"x": "0", "y": "0", "z": "0"}]}):
            with self.subTest(ruim), self.assertRaises(ErroFerramenta):
                self.bordas(**{"direcao": "x", **ruim})
            self.assertAlmostEqual(self.forma.Volume, volume, places=3)

    def test_acabamento_depois_de_salvar(self):
        self.chapa()
        self.bordas()
        self.bordas("1", "chanfro", "qualquer", "topo")
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = str(Path(pasta) / "peca.FCStd")
            self.doc.saveAs(arquivo)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(arquivo)
            self.o._documento = self.doc.Name
            self.medida("comprimento", "100")
            self.assertAlmostEqual(self.forma.BoundBox.XLength, 100, places=3)
            self.assertTrue(self.forma.isValid())

    def test_exportar(self):
        with tempfile.TemporaryDirectory() as pasta, \
                mock.patch.object(ferramentas, "pasta_exportacao", lambda: Path(pasta) / "ção"):
            with self.assertRaises(ErroFerramenta):
                self.o.executar("exportar", {"formatos": ["step"]})
            self.chapa()
            self.furo()
            self.o.executar("exportar", {"formatos": ["step", "stl"]})
            texto = self.o.executar("exportar", {"formatos": ["stl"]})["texto"]
            nomes = sorted(p.name for p in (Path(pasta) / "ção").iterdir())
            self.assertEqual(nomes, ["Peca_de_teste.step", "Peca_de_teste.stl", "Peca_de_teste_2.stl"])
            self.assertNotIn(pasta, texto)
            import Mesh
            import Part
            self.assertAlmostEqual(
                Part.read(str(Path(pasta) / "ção" / nomes[0])).Volume, self.forma.Volume, places=2)
            self.assertAlmostEqual(
                Mesh.Mesh(str(Path(pasta) / "ção" / nomes[1])).Volume, self.forma.Volume, delta=20)
            with self.assertRaises(ErroFerramenta):
                self.o.executar("exportar", {"formatos": ["exe"]})

    def test_furo_cego_de_cima(self):
        self.chapa()
        self.furo(deslocamento="espessura", passante=False, profundidade="4", sentido="contrario")
        self.assertAlmostEqual(self.forma.Volume, 40000 - math.pi * 36 * 4, places=3)

    def test_perfil_em_L_e_normais(self):
        pontos = [("0", "0"), ("40", "0"), ("40", "5"), ("5", "5"), ("5", "60"), ("0", "60")]
        limites = {"XY": ("ZMin", "ZMax", 0, 20), "XZ": ("YMin", "YMax", -20, 0), "YZ": ("XMin", "XMax", 0, 20)}
        for plano, (minimo, maximo, a, b) in limites.items():
            with self.subTest(plano):
                self.o.executar("nova_peca", {"nome": plano})
                doc = self.o._doc()
                self.o.executar("criar_esboco", {"nome": "Perfil", "plano": plano, "deslocamento": "0", "poligonos": [
                    {"pontos": [{"x": x, "y": y} for x, y in pontos]}]})
                self.o.executar("extrudar", {
                    "nome": "L", "esboco": "Perfil", "comprimento": "20", "sentido": "normal"})
                forma = doc.getObject("Corpo").Shape
                self.assertAlmostEqual(forma.Volume, (40 * 5 + 5 * 55) * 20, places=3)
                self.assertAlmostEqual(getattr(forma.BoundBox, minimo), a, places=3)
                self.assertAlmostEqual(getattr(forma.BoundBox, maximo), b, places=3)
                App.closeDocument(doc.Name)

    def test_erro_desfaz_a_etapa(self):
        self.chapa()
        antes, volume = [o.Name for o in self.doc.Objects], self.forma.Volume
        ruins = [
            lambda: self.furo(centros=[{"x": "500", "y": "0"}]),
            lambda: self.furo(diametro="nao_existe"),
            lambda: self.furo(passante=False),
            lambda: self.o.executar("extrudar", {
                "nome": "X", "esboco": "Nada", "comprimento": "5", "sentido": "normal"}),
            lambda: self.o.executar("definir_parametros", {"parametros": [par("espessura", "0")]}),
            lambda: self.o.executar("definir_parametros", {"parametros": [par("abc1", "5")]}),
            lambda: self.o.executar("apagar_tudo", {}),
            lambda: self.o.executar("furar", {"nome": "Furo"}),
        ]
        for i, acao in enumerate(ruins):
            with self.subTest(i):
                with self.assertRaises(ErroFerramenta):
                    acao()
                self.assertEqual([o.Name for o in self.doc.Objects], antes)
                self.assertAlmostEqual(self.forma.Volume, volume, places=3)
        self.assertIn("espessura=10", self.o.estado())

    def test_desfazer_uma_etapa(self):
        self.chapa()
        self.furo()
        self.assertEqual(self.o.ultima_mudanca(), "Pygmalion: Furo: Furo")
        self.o.desfazer()
        self.assertAlmostEqual(self.forma.Volume, 40000, places=3)
        self.assertIn("Furo: Furo", self.o.recado())
        self.assertEqual(self.o.recado(), "")

    def test_sem_peca(self):
        with self.assertRaises(ErroFerramenta):
            Oficina().executar("verificar_modelo", {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
