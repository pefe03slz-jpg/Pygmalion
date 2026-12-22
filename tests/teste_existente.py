"""Peças que não nasceram no Pygmalion. Rode com o Python do FreeCAD: python tests/teste_existente.py"""
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "addon" / "Pygmalion"))

import FreeCAD as App
import Part
import Sketcher
from pygmalion import existente
from pygmalion.ferramentas import ErroFerramenta, Oficina


def esboco(corpo, nome, plano, retangulos, circulo=None):
    """Retângulos (x, y, largura, altura) com cotas, como um usuário desenharia."""
    s = corpo.newObject("Sketcher::SketchObject", nome)
    s.AttachmentSupport = [(next(f for f in corpo.Origin.OriginFeatures if f.Role == plano), "")]
    s.MapMode = "FlatFace"
    for x, y, l, a in retangulos:
        p = [App.Vector(x, y), App.Vector(x + l, y), App.Vector(x + l, y + a), App.Vector(x, y + a)]
        g = [s.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]), False) for i in range(4)]
        for i in range(4):
            s.addConstraint(Sketcher.Constraint("Coincident", g[i], 2, g[(i + 1) % 4], 1))
            s.addConstraint(Sketcher.Constraint("Horizontal" if i % 2 == 0 else "Vertical", g[i]))
        for tipo, a_, b_, v in (("DistanceX", (g[0], 1), (g[0], 2), l), ("DistanceY", (g[1], 1), (g[1], 2), a),
                                ("DistanceX", (-1, 1), (g[0], 1), x), ("DistanceY", (-1, 1), (g[0], 1), y)):
            s.addConstraint(Sketcher.Constraint(tipo, *a_, *b_, v))
    if circulo:
        x, y, r = circulo
        s.addGeometry(Part.Circle(App.Vector(x, y), App.Vector(0, 0, 1), r), False)
    return s


def pad(corpo, nome, perfil, altura):
    o = corpo.newObject("PartDesign::Pad", nome)
    o.Profile, o.Length = perfil, altura
    corpo.Document.recompute()
    return o


class Base(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("divisoria")
        self.addCleanup(App.closeDocument, self.doc.Name)
        self.doc.UndoMode = 1
        self.corpo = self.doc.addObject("PartDesign::Body", "Body")
        self.o = Oficina()

    def fazer(self, ferramenta, **args):
        return self.o.executar(ferramenta, args)

    def adotar(self):
        App.setActiveDocument(self.doc.Name)
        self.assertTrue(self.o.adotar_da_tela())

    def caixa(self, nome):
        c = self.doc.getObject(nome).AddSubShape.BoundBox
        return [round(v, 3) for v in (c.XMin, c.XMax, c.YMin, c.YMax, c.ZMin, c.ZMax)]


class Divisoria(Base):
    """Uma base e duas extrusões soltas, de pé, no mesmo corpo."""

    def setUp(self):
        super().setUp()
        self.corpo.AllowCompound = True
        pad(self.corpo, "Pad", esboco(self.corpo, "Sketch", "XY_Plane", [(80, 80, 105, 200)]), 4)
        pad(self.corpo, "Pad001", esboco(self.corpo, "Sketch001", "YZ_Plane", [(84, 10, 190, 43)]), 3)
        pad(self.corpo, "Pad002", esboco(
            self.corpo, "Sketch002", "XZ_Plane", [(84, 20, 44, 43), (135, 20, 44, 43)]), 3)
        self.doc.recompute()
        self.assertEqual(len(self.corpo.Shape.Solids), 4)
        self.adotar()

    def test_descricao(self):
        texto = self.o.estado()
        for trecho in ("Corpo Body", "4 partes separadas", "Pad001", "Length=3", "cota8 DistanceX=105",
                       "X 80 a 185, Y 80 a 280, Z 0 a 4"):
            self.assertIn(trecho, texto)
        self.assertEqual(self.fazer("ler_peca")["texto"], texto)

    def test_juntar_no_centro_sem_mudar_medidas(self):
        self.fazer("posicionar", objetos=["Pad001"], referencia="Pad", x="centro", y="centro", z="encostar_depois")
        r = self.fazer("posicionar", objetos=["Pad002"], referencia="Pad", x="centro", y="centro", z="encostar_depois")
        self.assertIn("Tudo unido", r["texto"])
        self.assertEqual(self.caixa("Pad"), [80, 185, 80, 280, 0, 4])
        self.assertEqual(self.caixa("Pad001"), [131, 134, 85, 275, 4, 47])
        self.assertEqual(self.caixa("Pad002"), [85, 180, 178.5, 181.5, 4, 47])
        self.assertIn("Sem erros. Tamanho", self.fazer("verificar_modelo")["resumo"])
        self.o.desfazer()
        self.assertEqual(self.caixa("Pad002"), [84, 179, -3, 0, 20, 63])

    def test_grupo_giro_e_deslocamento(self):
        self.fazer("posicionar", objetos=["Pad001", "Pad002"], x="10", y="0", z="-5")
        self.assertEqual(self.caixa("Pad001"), [10, 13, 84, 274, 5, 48])
        self.assertEqual(self.caixa("Pad002"), [94, 189, -3, 0, 15, 58])
        self.fazer("posicionar", objetos=["Pad001"], x="0", y="0", z="0", giro={"eixo": "Z", "angulo": 90})
        self.assertEqual(self.caixa("Pad001"), [-83.5, 106.5, 177.5, 180.5, 5, 48])

    def test_recusas_nao_deixam_rastro(self):
        antes = [self.caixa(n) for n in ("Pad", "Pad001", "Pad002")]
        ruins = [
            ("posicionar", dict(objetos=["Nada"], x="1", y="0", z="0")),
            ("posicionar", dict(objetos=["Pad"], x="centro", y="0", z="0")),
            ("posicionar", dict(objetos=["Pad"], referencia="Pad", x="centro", y="0", z="0")),
            ("posicionar", dict(objetos=["Pad"], x="0", y="0", z="0")),
            ("mudar_medida", dict(objeto="Pad", medida="Length", valor="0")),
            ("mudar_medida", dict(objeto="Pad", medida="Label", valor="5")),
            ("mudar_medida", dict(objeto="Sketch", medida="cota0", valor="5")),
            ("remover", dict(objetos=["Sketch"])),
            ("remover", dict(objetos=["Body"])),
            ("remover", dict(objetos=["Pad002", "Nada"])),
            ("remover", dict(objetos=[])),
            ("unir_corpos", dict(nome="u", corpos=["Body"])),
            ("usar_corpo", dict(corpo="Pad")),
        ]
        for nome, args in ruins:
            with self.subTest(nome, **args), self.assertRaises(ErroFerramenta):
                self.fazer(nome, **args)
            self.assertEqual([self.caixa(n) for n in ("Pad", "Pad001", "Pad002")], antes)

    def test_medidas_e_etapas_novas(self):
        self.fazer("mudar_medida", objeto="Pad", medida="Length", valor="6")
        self.fazer("mudar_medida", objeto="Sketch", medida="cota8", valor="120")
        self.assertEqual(self.caixa("Pad"), [80, 200, 80, 280, 0, 6])
        self.fazer("definir_parametros", parametros=[
            {"nome": "grossura", "valor": "5", "unidade": "mm", "descricao": ""}])
        self.fazer("mudar_medida", objeto="Pad001", medida="Length", valor="grossura")
        self.fazer("definir_parametros", parametros=[
            {"nome": "grossura", "valor": "8", "unidade": "mm", "descricao": ""}])
        self.assertEqual(self.caixa("Pad001")[:2], [0, 8])
        with self.assertRaisesRegex(ErroFerramenta, "ligada"):
            self.fazer("mudar_medida", objeto="Pad001", medida="Length", valor="3")
        r = self.fazer("furar", nome="Furo", plano="XY", deslocamento="0", centros=[{"x": "100", "y": "100"}],
                       diametro="5", passante=True)
        self.assertIn("1 furo conferido", r["resumo"])
        self.fazer("remover", objetos=["Furo"])
        self.assertIsNone(self.doc.getObject("Esboco_Furo"))
        self.fazer("remover", objetos=["Pad001"])
        self.assertIsNone(self.doc.getObject("Sketch001"))
        self.assertEqual(len(self.corpo.Shape.Solids), 3)


class Outras(Base):
    def test_filete_do_usuario_acompanha(self):
        """Filete feito logo depois da extrusão, com os nomes de borda ainda provisórios."""
        p = pad(self.corpo, "Pad", esboco(self.corpo, "Sketch", "XY_Plane", [(0, 0, 60, 60)]), 10)
        f = self.corpo.newObject("PartDesign::Fillet", "Fillet")
        f.Base = (p, [f"Edge{i}" for i, e in enumerate(p.Shape.Edges, 1) if abs(e.tangentAt(0).z) > 0.9])
        f.Radius = 3
        self.doc.recompute()
        self.adotar()
        for lado in (80, 50):
            self.fazer("mudar_medida", objeto="Sketch", medida="cota8", valor=str(lado))
            self.assertAlmostEqual(self.corpo.Shape.Volume, lado * 600 - (4 - math.pi) * 90, places=3)

    def filetes_em_sequencia(self):
        p = pad(self.corpo, "Pad", esboco(self.corpo, "Sketch", "XY_Plane", [(0, 0, 60, 60)]), 10)
        for i in range(3):
            f = self.corpo.newObject("PartDesign::Fillet", f"Filete{i}")
            f.Base = (p, [next(f"Edge{n}" for n, e in enumerate(p.Shape.Edges, 1) if isinstance(e.Curve, Part.Line)
                               and abs(e.tangentAt(0).z) > 0.9 and len(e.Vertexes) == 2
                               and [round(e.Vertexes[0].X), round(e.Vertexes[0].Y)] == [[0, 0], [60, 0], [60, 60]][i])])
            f.Radius = 3
            self.doc.recompute()
            p = f
        self.adotar()

    def test_remover_varias_etapas(self):
        self.filetes_em_sequencia()
        with self.assertRaisesRegex(ErroFerramenta, "mande todas juntas"):
            self.fazer("remover", objetos=["Filete0"])
        self.assertIsNotNone(self.doc.getObject("Filete0"))
        self.fazer("remover", objetos=["Filete0", "Filete2", "Filete1"])
        self.assertAlmostEqual(self.corpo.Shape.Volume, 36000, places=3)
        self.o.desfazer()
        self.assertEqual(self.corpo.Tip.Name, "Filete2")

    def test_peca_com_defeito_da_para_consertar(self):
        self.filetes_em_sequencia()
        # Defeito simulado: o FreeCAD só produz um de verdade em geometrias bem específicas.
        com_defeito = lambda doc: doc.getObject("Filete1")
        valido = lambda: self.doc.getObject("Filete1") is None

        class Forma:
            def __init__(self, forma):
                self.forma = forma

            def isValid(self):
                return valido()

            def __getattr__(self, nome):
                return getattr(self.forma, nome)

        with mock.patch.object(existente, "origem_do_defeito", com_defeito), \
                mock.patch.object(Oficina, "_forma", lambda o, doc: Forma(self.corpo.Shape)):
            self.assertIn("a partir de 'Filete1'", self.o.estado())
            with self.assertRaisesRegex(ErroFerramenta, "começa em 'Filete1'"):
                self.fazer("acabar_bordas", nome="F", tipo="filete", medida="1", direcao="z", lado="qualquer")
            self.assertIn("ainda está com defeito", self.fazer("remover", objetos=["Filete2"])["texto"])
            self.assertNotIn("defeito", self.fazer("remover", objetos=["Filete1"])["texto"])
        self.assertEqual(self.corpo.Tip.Name, "Filete0")

    def test_corpos_separados(self):
        pad(self.corpo, "Pad", esboco(self.corpo, "Sketch", "XY_Plane", [(0, 0, 60, 60)]), 10)
        outro = self.doc.addObject("PartDesign::Body", "Tampa")
        pad(outro, "Pad001", esboco(outro, "Sketch001", "XY_Plane", [(0, 0, 20, 20)]), 5)
        outro.Placement = App.Placement(App.Vector(200, 0, 0), App.Rotation(App.Vector(0, 0, 1), 90))
        self.doc.recompute()
        self.adotar()
        with self.assertRaisesRegex(ErroFerramenta, "não se encostam"):
            self.fazer("unir_corpos", nome="Uniao", corpos=["Body", "Tampa"])
        self.fazer("posicionar", objetos=["Tampa"], referencia="Body", x="centro", y="centro", z="encostar_depois")
        c = outro.Shape.BoundBox
        self.assertEqual([round(v, 3) for v in (c.XMin, c.YMin, c.ZMin)], [20, 20, 10])
        self.fazer("posicionar", objetos=["Pad001"], x="5", y="0", z="0")  # etapa dentro de um corpo girado
        self.assertAlmostEqual(outro.Shape.BoundBox.XMin, 25, places=3)
        self.fazer("unir_corpos", nome="Uniao", corpos=["Body", "Tampa"])
        self.assertAlmostEqual(self.corpo.Shape.Volume, 38000, places=3)
        self.assertIn("38000", self.fazer("verificar_modelo")["texto"])

    def test_solidos_sem_corpo(self):
        self.doc.removeObject("Body")
        for nome, x in (("Caixa", 0), ("Bloco", 50)):
            o = self.doc.addObject("Part::Box", nome)
            o.Placement.Base.x = x
        self.doc.recompute()
        self.adotar()
        self.assertIn("Length=10", self.o.estado())
        self.fazer("mudar_medida", objeto="Caixa", medida="Height", valor="30")
        self.fazer("posicionar", objetos=["Bloco"], referencia="Caixa", x="centro", y="centro", z="encostar_depois")
        self.assertAlmostEqual(self.doc.Bloco.Shape.BoundBox.ZMin, 30, places=4)
        with self.assertRaisesRegex(ErroFerramenta, "Corpo do Part Design"):
            self.fazer("furar", nome="F", plano="XY", deslocamento="0", centros=[{"x": "5", "y": "5"}],
                       diametro="3", passante=True)

    def test_so_adota_peca_de_verdade(self):
        self.assertFalse(self.o.adotar_da_tela())  # documento sem sólido
        self.fazer("nova_peca", nome="Minha")
        minha = self.o._doc().Name
        self.addCleanup(App.closeDocument, minha)
        pad(self.corpo, "Pad", esboco(self.corpo, "Sketch", "XY_Plane", [(0, 0, 60, 60)]), 10)
        App.setActiveDocument(minha)
        self.assertFalse(self.o.adotar_da_tela())
        App.setActiveDocument(self.doc.Name)
        self.assertEqual(self.o.nome_da_peca(), "divisoria")
        self.assertTrue(self.o.adotar_da_tela())
        self.assertFalse(self.o.adotar_da_tela())


if __name__ == "__main__":
    unittest.main(verbosity=2)
