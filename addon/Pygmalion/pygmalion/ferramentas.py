"""Ferramentas que a IA pode usar. Tudo aqui roda na thread principal do FreeCAD.

Cada chamada é uma transação: se algo falha, a peça volta ao estado anterior.
"""
import base64
import re
import tempfile
import unicodedata
from pathlib import Path

import FreeCAD as App
import Part
import Sketcher

from . import existente
from .esquemas import NOMES_MODELAGEM, descrever
from .existente import ErroPeca
from .expressoes import ErroMedida, traduzir

PLANILHA = "Parametros"
_NOME_PARAMETRO = re.compile(r"[a-z][a-z0-9_]{2,39}")
_PARECE_CELULA = re.compile(r"[a-z]{1,3}[0-9]+")
_EIXOS = {"X": App.Vector(1, 0, 0), "Y": App.Vector(0, 1, 0), "Z": App.Vector(0, 0, 1)}
_ESPELHOS = {"X": "YZ_Plane", "Y": "XZ_Plane", "Z": "XY_Plane"}
_LADOS = {"topo": ("ZMin", "ZMax"), "base": ("ZMax", "ZMin"), "direita": ("XMin", "XMax"),
          "esquerda": ("XMax", "XMin"), "tras": ("YMin", "YMax"), "frente": ("YMax", "YMin")}
_REPETEM = ("PartDesign::Pad", "PartDesign::Pocket", "PartDesign::Hole")
SEM_TRANSACAO = {"nova_peca", "verificar_modelo", "exportar", "ler_peca", "usar_corpo"}
_PLANOS = {"XY": "XY_Plane", "XZ": "XZ_Plane", "YZ": "YZ_Plane"}


class ErroFerramenta(Exception):
    """Erro com mensagem útil para a IA corrigir a chamada."""


def _numero(valor):
    return f"{round(valor, 2) + 0.0:.2f}".rstrip("0").rstrip(".")  # + 0.0 evita "-0"


def pasta_exportacao():
    from PySide import QtCore

    local = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.DocumentsLocation)
    return Path(local or Path.home()) / "Pygmalion"


class Oficina:
    """Executa as ferramentas na peça criada pelo chat."""

    def __init__(self):
        self._documento = None
        self._corpo_nome = "Corpo"
        self.adotada = False  # peça que já existia, e não feita nesta conversa
        self._solidos_antes, self._ruins_antes = 1, set()
        self._defeito_antes = False  # a forma já era inválida antes da etapa atual
        self._recados = []  # o que a IA precisa saber na próxima mensagem

    # --- execução -----------------------------------------------------------

    def executar(self, nome, args):
        """Devolve {"texto" para a IA, "resumo"? para o usuário, "imagem"?}. Lança ErroFerramenta se não der."""
        funcoes = {n: getattr(self, "_" + n) for n in NOMES_MODELAGEM}
        if nome not in funcoes:
            raise ErroFerramenta(f"A ferramenta '{nome}' não existe.")
        if not isinstance(args, dict):
            raise ErroFerramenta("Argumentos inválidos.")
        if nome in SEM_TRANSACAO:
            return self._chamar(funcoes[nome], args)
        doc = self._doc()
        if self.em_edicao():
            raise ErroFerramenta("O usuário está com uma edição aberta no painel Tarefas. Peça para ele fechar.")
        forma = self._forma(doc)
        self._solidos_antes = max(1, len(forma.Solids))
        self._defeito_antes = not forma.isNull() and not forma.isValid()
        self._ruins_antes = self._ruins(doc)
        doc.openTransaction(self.nome_transacao(nome, args))
        try:
            resultado = self._chamar(funcoes[nome], args)
            doc.commitTransaction()
            return resultado
        except Exception:
            doc.abortTransaction()
            doc.recompute()
            raise

    @staticmethod
    def nome_transacao(nome, args):
        return f"Pygmalion: {descrever(nome, args)}"[:80]

    def ultima_mudanca(self):
        """Nome da mudança que o desfazer do FreeCAD tiraria agora, ou vazio."""
        nomes = self._doc().UndoNames
        return nomes[0] if nomes else ""

    def desfazer(self):
        doc = self._doc()
        nome = self.ultima_mudanca()
        doc.undo()
        doc.recompute()
        self._recados.append(f"O usuário desfez esta etapa pelo painel: {nome.removeprefix('Pygmalion: ')}.")

    def recado(self):
        """Avisos pendentes para a IA. Cada um sai uma vez só."""
        texto, self._recados = " ".join(self._recados), []
        return texto

    def tem_solido(self):
        try:
            return self._volume(self._doc()) > 0
        except ErroFerramenta:
            return False

    @staticmethod
    def _chamar(funcao, args):
        try:
            return funcao(**args)
        except ErroFerramenta:
            raise
        except (ErroMedida, ErroPeca) as erro:
            raise ErroFerramenta(str(erro)) from None
        except (TypeError, KeyError, AttributeError) as erro:
            raise ErroFerramenta(f"Argumentos inválidos: {erro}") from erro
        except Exception as erro:
            raise ErroFerramenta(f"O FreeCAD recusou a operação: {erro}") from erro

    def _doc(self):
        if self._documento not in App.listDocuments():
            self._documento = None
            raise ErroFerramenta("Não há peça aberta. Use nova_peca primeiro.")
        return App.getDocument(self._documento)

    # --- peça em uso ----------------------------------------------------------

    @staticmethod
    def em_edicao():
        """Com um esboço ou etapa abertos, a mudança se misturaria com a do usuário."""
        if not App.GuiUp:
            return False
        import FreeCADGui as Gui

        return bool(Gui.Control.activeDialog())

    @staticmethod
    def _da_tela():
        doc = App.ActiveDocument
        return doc if doc is not None and existente.tem_solido(doc) else None

    def nome_da_peca(self, da_tela=True):
        """Título da peça que o próximo pedido vai usar, ou vazio."""
        doc = self._da_tela() if da_tela else None
        if doc is None and self._documento in App.listDocuments():
            doc = App.getDocument(self._documento)
        return doc.Label if doc is not None else ""

    def adotar_da_tela(self):
        """Passa a trabalhar no documento que está na tela. Devolve True se mudou de peça."""
        doc = self._da_tela()
        if doc is None or doc.Name == self._documento:
            return False
        self._documento, self.adotada = doc.Name, True
        doc.UndoMode = 1
        corpos = [o for o in existente.pecas(doc) if o.TypeId == "PartDesign::Body"]
        self._corpo_nome = corpos[0].Name if corpos else ""
        if App.GuiUp and len(corpos) > 1:
            import FreeCADGui as Gui

            for o in Gui.Selection.getSelection(doc.Name):
                corpo = o if o in corpos else existente.corpo_de(o)
                if corpo in corpos:
                    self._corpo_nome = corpo.Name
                    break
        return True

    def _corpo(self, doc):
        corpo = doc.getObject(self._corpo_nome) if self._corpo_nome else None
        if corpo is None or corpo.TypeId != "PartDesign::Body":
            raise ErroFerramenta(
                "Esta peça não tem um Corpo do Part Design para receber etapas. Dá para posicionar e mudar medidas.")
        return corpo

    def _forma(self, doc):
        """A peça inteira. Numa peça adotada, todos os corpos."""
        return existente.forma_toda(doc) if self.adotada else self._corpo(doc).Shape

    def _parametros(self, doc):
        planilha = doc.getObject(PLANILHA)
        if planilha is None or planilha.TypeId != "Spreadsheet::Sheet":
            return {}
        valores = {}
        celulas = [re.fullmatch(r"([A-Z]+)(\d+)", c) for c in planilha.getNonEmptyCells()]
        for celula in sorted(celulas, key=lambda c: (int(c[2]), c[1])):
            alias = planilha.getAlias(celula[0])
            if not alias:
                continue
            valor = planilha.get(alias)
            if hasattr(valor, "Unit"):
                valores[alias] = (float(valor.Value), 0 if valor.Unit == App.Units.Unit() else 1)
            elif isinstance(valor, (int, float)):
                valores[alias] = (float(valor), 0)
        return valores

    @staticmethod
    def _montar_planilha(doc):
        planilha = doc.addObject("Spreadsheet::Sheet", PLANILHA)
        for celula, texto in (("A1", "Parâmetro"), ("B1", "Valor"), ("C1", "Descrição")):
            planilha.set(celula, texto)
        planilha.setStyle("A1:C1", "bold")
        planilha.setColumnWidth("A", 150)
        planilha.setColumnWidth("C", 260)
        return planilha

    # --- ferramentas --------------------------------------------------------

    def _nova_peca(self, nome):
        limpo = unicodedata.normalize("NFKD", str(nome)).encode("ascii", "ignore").decode()
        limpo = re.sub(r"\W+", "_", limpo).strip("_")[:40] or "Peca"
        if limpo[0].isdigit():
            limpo = "Peca_" + limpo
        doc = App.newDocument(limpo, str(nome).strip()[:80] or "Peça")
        doc.UndoMode = 1
        self._montar_planilha(doc)
        doc.addObject("PartDesign::Body", "Corpo")
        doc.recompute()
        self._documento, self._corpo_nome, self.adotada = doc.Name, "Corpo", False
        return {"texto": f"Documento '{doc.Label}' criado."}

    def _definir_parametros(self, parametros):
        if not parametros:
            raise ErroFerramenta("Informe ao menos um parâmetro.")
        doc = self._doc()
        planilha = doc.getObject(PLANILHA) or self._montar_planilha(doc)
        if planilha.TypeId != "Spreadsheet::Sheet":
            raise ErroFerramenta(f"O nome '{PLANILHA}' já é usado por outro objeto da peça.")
        antes, fora_antes = self._corpo_solido(doc), self._furos(doc)[1]
        for p in parametros:
            nome, unidade = p["nome"], p["unidade"]
            if not _NOME_PARAMETRO.fullmatch(nome) or _PARECE_CELULA.fullmatch(nome):
                raise ErroFerramenta(
                    f"Nome '{nome}' inválido. Use minúsculas sem acento, 3 letras ou mais, "
                    "e nada que pareça célula de planilha, como 'abc1'.")
            atuais = self._parametros(doc)
            celula = planilha.getCellFromAlias(nome)
            if celula:
                linha = int(celula[1:])
                if celula[0] != "B":
                    raise ErroFerramenta(f"O parâmetro '{nome}' fica fora do lugar esperado na planilha do usuário.")
            else:
                usadas = [int(re.sub(r"\D", "", c)) for c in planilha.getNonEmptyCells()]
                linha = max(usadas, default=1) + 1
            conhecidos = {n: v for n, v in atuais.items() if n != nome}
            expressao, _ = traduzir(p["valor"], conhecidos, prefixo="", dimensao=1 if unidade == "mm" else 0)
            if not celula or not self.adotada:
                planilha.set(f"A{linha}", nome)
            planilha.set(f"B{linha}", "=" + expressao)
            if not celula or not self.adotada:
                planilha.set(f"C{linha}", str(p["descricao"])[:200].lstrip("="))
            if not celula:
                planilha.setAlias(f"B{linha}", nome)
            planilha.recompute()
        self._recalcular(doc)
        if antes and not self._corpo_solido(doc):
            raise ErroFerramenta("Com essas medidas a peça deixa de ser um sólido válido.")
        fora = [f for f in self._furos(doc)[1] if f[0] not in {a for a, _ in fora_antes}]
        if fora:
            raise ErroFerramenta(f"Com essas medidas, {self._dizer_fora(fora)}")
        resumo = ", ".join(f"{n}={_numero(v)}" for n, (v, _) in self._parametros(doc).items())
        mudou = {p["nome"] for p in parametros}
        visivel = "\n".join(
            f"{n} = {_numero(v)}{' mm' if d else ''}".replace(".", ",")
            for n, (v, d) in self._parametros(doc).items() if n in mudou)
        return {"texto": f"Parâmetros: {resumo}.", "resumo": visivel}

    def _criar_esboco(self, nome, plano, deslocamento, retangulos=(), circulos=(), poligonos=()):
        if not (retangulos or circulos or poligonos):
            raise ErroFerramenta("O esboço precisa de ao menos uma forma.")
        doc = self._doc()
        esboco = self._novo_esboco(doc, nome, plano, deslocamento)
        desenho = _Desenho(esboco, self._parametros(doc))
        for r in retangulos:
            desenho.retangulo(**r)
        for c in circulos:
            desenho.circulo(**c)
        for p in poligonos:
            desenho.poligono(p["pontos"])
        self._recalcular(doc)
        self._conferir_restricoes(esboco)
        return {"texto": f"Esboço '{esboco.Name}' criado e totalmente restrito."}

    def _extrudar(self, nome, esboco, comprimento, sentido):
        doc = self._doc()
        perfil = doc.getObject(esboco)
        if perfil is None or perfil.TypeId != "Sketcher::SketchObject":
            raise ErroFerramenta(f"O esboço '{esboco}' não existe.")
        antes = self._volume(doc)
        pad = self._corpo(doc).newObject("PartDesign::Pad", self._id(nome))
        pad.Label = str(nome)[:80]
        pad.Profile = perfil
        self._medida(doc, pad, "Length", comprimento)
        if sentido == "simetrico":
            pad.SideType = "Symmetric"
        pad.Reversed = sentido == "contrario"
        self._recalcular(doc)
        self._conferir_solido(doc)
        if self._volume(doc) <= antes + 1e-6:
            raise ErroFerramenta("A extrusão não somou material: ela está toda dentro da peça.")
        perfil.Visibility = False
        return {"texto": self._resumo(doc, pad), "resumo": self._tamanho(doc)}

    def _furar(self, nome, plano, deslocamento, centros, diametro, passante, profundidade=None, sentido="contrario",
               rebaixo=None):
        doc = self._doc()
        antes = self._volume(doc)
        if not antes:
            raise ErroFerramenta("Ainda não há material para furar.")
        if not centros:
            raise ErroFerramenta("Informe ao menos um centro.")
        if not passante and profundidade is None:
            raise ErroFerramenta("Furo cego precisa de profundidade.")
        esboco = self._novo_esboco(doc, f"Esboco_{nome}", plano, deslocamento)
        desenho = _Desenho(esboco, self._parametros(doc))
        for c in centros:
            desenho.circulo(c["x"], c["y"], diametro)
        doc.recompute()
        self._conferir_restricoes(esboco)
        pontos = {(round(c.x, 4), round(c.y, 4)) for c in (
            g.Center for g in esboco.Geometry if isinstance(g, Part.Circle))}
        if len(pontos) < len(centros):
            raise ErroFerramenta("Há furos repetidos no mesmo lugar.")
        base = (self._corpo(doc).Tip or self._corpo(doc)).Shape.copy()
        furo = self._corpo(doc).newObject(
            "PartDesign::Hole" if rebaixo else "PartDesign::Pocket", self._id(nome))
        furo.Label = str(nome)[:80]
        furo.Profile = esboco
        if rebaixo:
            self._com_rebaixo(doc, furo, base, diametro, None if passante else profundidade, sentido, rebaixo)
        elif passante:
            furo.Type = "ThroughAll"
            furo.SideType = "Symmetric"
        else:
            self._medida(doc, furo, "Length", profundidade)
            furo.Reversed = sentido == "normal"
        self._recalcular(doc)
        _, fora = self._furos(doc, [furo])
        if fora:
            raise ErroFerramenta(
                f"{len(fora)} de {len(centros)} furos não pegam material: {self._dizer_fora(fora)} "
                "Confira plano, deslocamento, centros e sentido.")
        self._conferir_solido(doc)
        if self._volume(doc) >= antes - 1e-6:
            raise ErroFerramenta("O furo não removeu material: confira plano, deslocamento, centros e sentido.")
        esboco.Visibility = False
        conta = "1 furo conferido" if len(centros) == 1 else f"{len(centros)} furos conferidos"
        return {"texto": f"{self._resumo(doc, furo)} {conta}.", "resumo": f"{conta}. {self._tamanho(doc)}"}

    def _com_rebaixo(self, doc, furo, base, diametro, profundidade, sentido, rebaixo):
        conico = rebaixo["tipo"] == "conico"
        if not conico and not rebaixo.get("profundidade"):
            raise ErroFerramenta("Rebaixo cilíndrico precisa de profundidade.")
        furo.ThreadType = "None"
        furo.Threaded = False
        furo.Reversed = sentido == "normal"
        self._medida(doc, furo, "Diameter", diametro)
        if profundidade is None:
            furo.DepthType = "ThroughAll"
        else:
            furo.DepthType = "Dimension"
            self._medida(doc, furo, "Depth", profundidade)
            furo.DrillPoint = "Flat"
        furo.HoleCutType = "Countersink" if conico else "Counterbore"
        self._medida(doc, furo, "HoleCutDiameter", rebaixo["diametro"])
        raio, raio_furo = furo.HoleCutDiameter.Value / 2, furo.Diameter.Value / 2
        if raio <= raio_furo:
            raise ErroFerramenta("O rebaixo precisa ser mais largo que o furo.")
        if conico:
            furo.HoleCutCountersinkAngle = 90
            fundo = raio - raio_furo
        else:
            self._medida(doc, furo, "HoleCutDepth", rebaixo["profundidade"])
            fundo = furo.HoleCutDepth.Value
        for centro, direcao in self._entradas(furo):
            fatia = 0.02
            dentro = Part.makeCylinder(raio, fatia, centro, direcao)
            antes = Part.makeCylinder(raio, fatia, centro, -direcao)
            if dentro.common(base).Volume < dentro.Volume / 2 or antes.common(base).Volume > 1e-6:
                raise ErroFerramenta(
                    "O rebaixo não começa na face da peça: o plano deslocado precisa ser a face por onde entra a "
                    "cabeça do parafuso, com o sentido apontando para dentro.")
            resto = Part.makeCylinder(raio_furo, base.BoundBox.DiagonalLength, centro + direcao * fundo, direcao)
            if resto.common(base).Volume < 1e-6 or (profundidade is not None and furo.Depth.Value <= fundo):
                raise ErroFerramenta("O rebaixo é fundo demais: não sobra furo depois dele.")

    def _repetir(self, nome, etapas, tipo, eixo, quantidade=None, espacamento=None, sentido="normal"):
        doc = self._doc()
        corpo = self._corpo(doc)
        if eixo not in _EIXOS:
            raise ErroFerramenta(f"Eixo '{eixo}' inválido.")
        originais = [doc.getObject(str(e)) for e in etapas]
        if not originais or any(o is None or o.TypeId not in _REPETEM for o in originais):
            raise ErroFerramenta("Só dá para repetir etapas feitas por extrudar ou furar. Confira os nomes.")
        antes = self._volume(doc)
        origem = {f.Role: f for f in corpo.Origin.OriginFeatures}
        tipos = {"linear": "LinearPattern", "circular": "PolarPattern", "espelho": "Mirrored"}
        copia = corpo.newObject(f"PartDesign::{tipos[tipo]}", self._id(nome))
        copia.Label = str(nome)[:80]
        copia.Originals = originais
        if tipo == "espelho":
            copia.MirrorPlane = (origem[_ESPELHOS[eixo]], [""])
        else:
            if not quantidade:
                raise ErroFerramenta("Informe a quantidade total.")
            expressao, vezes = traduzir(quantidade, self._parametros(doc), dimensao=0)
            if vezes != int(vezes) or not 2 <= vezes <= 200:
                raise ErroFerramenta("A quantidade precisa ser um número inteiro de 2 a 200.")
            copia.Occurrences = int(vezes)
            copia.setExpression("Occurrences", expressao)
            referencia = (origem[f"{eixo}_Axis"], [""])
            if tipo == "circular":
                copia.Axis = referencia
                copia.Angle = 360
            else:
                if not espacamento:
                    raise ErroFerramenta("Informe o espaçamento.")
                copia.Direction = referencia
                copia.Mode = "Spacing"
                self._medida(doc, copia, "Offset", espacamento)
                copia.Reversed = sentido == "contrario"
        corpo.Tip = copia
        self._recalcular(doc)
        total, fora = self._furos(doc, [copia])
        if fora:
            raise ErroFerramenta(
                f"{len(fora)} furos repetidos não pegam material novo: {self._dizer_fora(fora)} "
                "Confira eixo, espaçamento, quantidade e sentido.")
        self._conferir_solido(doc)
        if abs(self._volume(doc) - antes) < 1e-6:
            raise ErroFerramenta("A repetição não mudou a peça: as cópias caíram no mesmo lugar.")
        conta = f"{total} furos a mais, conferidos. " if total > 1 else "1 furo a mais, conferido. " if total else ""
        return {"texto": f"{self._resumo(doc, copia)} {conta}".strip(), "resumo": conta + self._tamanho(doc)}

    def _acabar_bordas(self, nome, tipo, medida, direcao, lado, perto_de=()):
        doc = self._doc()
        corpo = self._corpo(doc)
        if not self._volume(doc):
            raise ErroFerramenta("Ainda não há peça para dar acabamento.")
        if self._defeito_antes:
            raise ErroFerramenta(self._dizer_defeito(doc))
        self._firmar_nomes(doc)
        base = corpo.Tip
        bordas = self._escolher_bordas(base.Shape, direcao, lado, [
            App.Vector(*(traduzir(p[e], self._parametros(doc))[1] for e in "xyz")) for p in perto_de or ()])
        filete = tipo == "filete"
        acabamento = corpo.newObject("PartDesign::Fillet" if filete else "PartDesign::Chamfer", self._id(nome))
        acabamento.Label = str(nome)[:80]
        acabamento.Base = (base, bordas)
        self._medida(doc, acabamento, "Radius" if filete else "Size", medida)
        antes = self._volume(doc)
        try:
            self._recalcular(doc)
            self._conferir_solido(doc)
        except ErroFerramenta:
            raise ErroFerramenta(
                f"A medida '{medida}' não cabe em alguma das {len(bordas)} bordas escolhidas. "
                "Use uma medida menor ou escolha menos bordas.") from None
        if abs(self._volume(doc) - antes) < 1e-9:
            raise ErroFerramenta("O acabamento não mudou a peça.")
        conta = "1 borda" if len(bordas) == 1 else f"{len(bordas)} bordas"
        return {"texto": f"{self._resumo(doc, acabamento)} {conta}.", "resumo": f"{conta}. {self._tamanho(doc)}"}

    # --- peça que já existe ---------------------------------------------------

    def _ler_peca(self):
        doc = self._doc()
        resultado = {"texto": existente.descrever(doc, self._corpo_nome, self._selecao(doc)), "resumo": doc.Label}
        parametros = self._parametros(doc)
        if parametros:
            resultado["texto"] += "\nParâmetros da planilha: " + ", ".join(
                f"{n}={_numero(v)}" for n, (v, _) in parametros.items()) + "."
        imagem = self._captura(doc)
        if imagem:
            resultado["imagem"] = imagem
        return resultado

    def _usar_corpo(self, corpo):
        o = existente.objeto(self._doc(), corpo)
        if o.TypeId != "PartDesign::Body":
            raise ErroFerramenta(f"'{corpo}' não é um corpo.")
        self._corpo_nome = o.Name
        return {"texto": f"As próximas etapas vão para o corpo '{o.Name}'.", "resumo": o.Label}

    def _mudar_medida(self, objeto, medida, valor):
        doc = self._doc()
        o = existente.objeto(doc, objeto)
        fora_antes = {f[0] for f in self._furos(doc)[1]} if self._corpo_nome else set()
        antes, depois = existente.mudar_medida(o, str(medida), valor, self._parametros(doc))
        self._recalcular(doc)
        if not self._aceitavel(doc):
            raise ErroFerramenta("Com essa medida a peça se parte ou deixa de ser um sólido válido.")
        self._conferir_furos_novos(doc, fora_antes)
        mudanca = f"{o.Label}: {_numero(antes)} → {_numero(depois)}"
        return {"texto": f"{mudanca}. {self._resumo(doc)} {self._dizer_defeito(doc)}".strip(),
                "resumo": mudanca.replace(".", ",")}

    def _conferir_furos_novos(self, doc, fora_antes):
        fora = [f for f in self._furos(doc)[1] if f[0] not in fora_antes] if self._corpo_nome else []
        if fora:
            raise ErroFerramenta(f"Assim, {self._dizer_fora(fora)}")

    def _posicionar(self, objetos, referencia="", x="0", y="0", z="0", giro=None):
        doc = self._doc()
        parametros = self._parametros(doc)
        if not objetos:
            raise ErroFerramenta("Informe o que mover.")
        alvos = [existente.objeto(doc, n) for n in objetos]
        ref = existente.objeto(doc, referencia) if referencia else None
        if ref in alvos:
            raise ErroFerramenta("A referência não pode estar entre os objetos que se movem.")
        fora_antes = {f[0] for f in self._furos(doc)[1]} if self._corpo_nome else set()
        outros = [o for p in existente.pecas(doc) for o in ([p] + list(getattr(p, "Group", [])))
                  if o not in alvos and (hasattr(o, "AddSubShape") or o is p and p.TypeId != "PartDesign::Body")]
        posicoes = {o.Name: existente.caixa(o) for o in outros}
        if giro:
            if giro["eixo"] not in _EIXOS:
                raise ErroFerramenta(f"Eixo '{giro['eixo']}' inválido.")
            centro = existente.juntar_caixas(alvos).Center
            rotacao = App.Rotation(_EIXOS[giro["eixo"]], float(giro["angulo"]))
            existente.mover(alvos, App.Placement(centro, App.Rotation()) * App.Placement(App.Vector(), rotacao)
                            * App.Placement(-centro, App.Rotation()))
            self._recalcular(doc)
        caixa = existente.juntar_caixas(alvos)
        caixa_ref = existente.caixa(ref) if ref else None
        passo = App.Vector(*(existente.deslocamento(r, e, caixa, caixa_ref, parametros)
                             for e, r in zip("XYZ", (x, y, z))))
        if passo.Length < 1e-9 and not giro:
            raise ErroFerramenta("Já está nessa posição.")
        existente.mover(alvos, App.Placement(passo, App.Rotation()))
        self._recalcular(doc)
        agora = existente.juntar_caixas(alvos)
        if (agora.Center - caixa.Center - passo).Length > 1e-3:
            raise ErroFerramenta("O objeto não foi para o lugar pedido: ele está preso a outra etapa.")
        if not self._forma(doc).isValid():
            raise ErroFerramenta("Nessa posição a forma fica inválida.")
        self._conferir_furos_novos(doc, fora_antes)
        juntos = [o.Label for o in outros if (existente.caixa(o).Center - posicoes[o.Name].Center).Length > 1e-3]
        partes = len(self._forma(doc).Solids)
        situacao = "Tudo unido numa peça só." if partes == 1 else f"{partes} partes separadas."
        extra = f" Também se moveram, por dependerem do que mudou: {', '.join(juntos)}." if juntos else ""
        nomes = ", ".join(o.Label for o in alvos)
        return {"texto": f"{nomes}: X {_numero(agora.XMin)} a {_numero(agora.XMax)}, Y {_numero(agora.YMin)} a "
                         f"{_numero(agora.YMax)}, Z {_numero(agora.ZMin)} a {_numero(agora.ZMax)}. {situacao}{extra}",
                "resumo": f"{nomes}. {situacao}{extra}"}

    def _remover(self, objetos):
        doc = self._doc()
        if not isinstance(objetos, list) or not objetos:
            raise ErroFerramenta("Informe a lista de etapas para remover.")
        alvos = list(dict.fromkeys(existente.objeto(doc, n) for n in objetos))
        if any(existente.corpo_de(o) is None or o.TypeId == "Sketcher::SketchObject" for o in alvos):
            raise ErroFerramenta("Só dá para remover etapas de um corpo, como extrusão, furo ou filete.")
        nomes = ", ".join(o.Label for o in alvos)
        # Da última para a primeira: assim nenhuma fica apoiada numa etapa que já saiu.
        ordem = {o: i for corpo in {existente.corpo_de(o) for o in alvos} for i, o in enumerate(corpo.Group)}
        for o in sorted(alvos, key=ordem.get, reverse=True):
            corpo = existente.corpo_de(o)
            perfil = o.Profile[0] if getattr(o, "Profile", None) else None
            corpo.removeObject(o)
            doc.removeObject(o.Name)
            if perfil is not None and not [p for p in perfil.InList if p != corpo and p.TypeId != "App::Origin"]:
                corpo.removeObject(perfil)
                doc.removeObject(perfil.Name)
        try:
            self._recalcular(doc)
        except ErroFerramenta as erro:
            raise ErroFerramenta(
                f"{erro} Outras etapas dependem do que sairia. Se elas também devem sair, mande todas juntas em "
                "'objetos'.") from None
        if not self._aceitavel(doc):
            raise ErroFerramenta("Sem isso a peça se parte ou fica vazia.")
        saiu = "removido" if len(alvos) == 1 else "removidos"
        return {"texto": f"{nomes} {saiu}. {self._resumo(doc)} {self._dizer_defeito(doc)}".strip(),
                "resumo": self._tamanho(doc)}

    def _unir_corpos(self, nome, corpos):
        doc = self._doc()
        alvos = [existente.objeto(doc, c) for c in corpos]
        if len(set(alvos)) < 2 or any(o.TypeId != "PartDesign::Body" for o in alvos):
            raise ErroFerramenta("Informe dois corpos ou mais. Extrusões do mesmo corpo se unem sozinhas ao encostar.")
        base = alvos[0]
        antes = len(base.Shape.Solids)
        uniao = base.newObject("PartDesign::Boolean", self._id(nome))
        uniao.Label = str(nome)[:80]
        uniao.Type = "Fuse"
        uniao.setObjects(alvos[1:])
        base.Tip = uniao
        self._recalcular(doc)
        if not base.Shape.isValid() or len(base.Shape.Solids) > antes:
            raise ErroFerramenta("Os corpos não se encostam. Use posicionar antes de unir.")
        self._corpo_nome = base.Name
        return {"texto": f"Corpos unidos em '{base.Name}'. {self._resumo(doc)}", "resumo": self._tamanho(doc)}

    def _exportar(self, formatos):
        if not formatos or any(f not in ("step", "stl") for f in formatos):
            raise ErroFerramenta("Escolha step, stl ou os dois.")
        pasta = pasta_exportacao()
        pasta.mkdir(parents=True, exist_ok=True)
        nome = base = self.nome_arquivo()
        n = 1
        while any((pasta / f"{nome}.{f}").exists() for f in formatos):  # nunca escreve por cima
            n += 1
            nome = f"{base}_{n}"
        for formato in formatos:
            self.exportar_para(pasta / f"{nome}.{formato}")
        arquivos = ", ".join(f"{nome}.{f}" for f in dict.fromkeys(formatos))
        return {"texto": f"Salvo na pasta Pygmalion dos Documentos: {arquivos}.", "resumo": f"{arquivos}\nEm {pasta}"}

    def _verificar_modelo(self):
        doc = self._doc()
        self._ruins_antes = set()
        self._recalcular(doc)
        if not self._volume(doc):
            raise ErroFerramenta("A peça ainda não tem material.")
        partes = len(self._forma(doc).Solids)
        if self.adotada:
            if not self._forma(doc).isValid():
                raise ErroFerramenta(self._dizer_defeito(doc) or "A forma da peça tem defeitos.")
        else:
            self._conferir_solido(doc)
        total, fora = self._furos(doc) if self._corpo_nome else (0, [])
        if fora and not self.adotada:
            raise ErroFerramenta(self._dizer_fora(fora).capitalize())
        conta = f" Furos: {total}." if total else ""
        if partes > 1:
            conta += f" {partes} partes separadas."
        resultado = {
            "texto": self._resumo(doc) + conta + "\n" + self.estado(),
            "resumo": f"Sem erros.{conta} {self._tamanho(doc)}"}
        imagem = self._captura(doc)
        if imagem:
            resultado["imagem"] = imagem
        return resultado

    # --- apoio --------------------------------------------------------------

    def nome_arquivo(self):
        return self._id(self._doc().Label)

    def exportar_para(self, caminho):
        """Grava STEP ou STL, conforme a extensão."""
        doc = self._doc()
        self._recalcular(doc)
        if not self.adotada:
            self._conferir_solido(doc)
        forma, caminho = self._forma(doc), Path(caminho)
        if caminho.suffix.lower() == ".stl":
            import MeshPart

            MeshPart.meshFromShape(Shape=forma, LinearDeflection=0.05, AngularDeflection=0.2).write(str(caminho))
        else:
            forma.exportStep(str(caminho))
        if not caminho.is_file() or not caminho.stat().st_size:
            raise ErroFerramenta("O arquivo não foi gravado. Confira a pasta e o espaço em disco.")

    def _firmar_nomes(self, doc):
        """O FreeCAD troca os nomes internos das bordas nos primeiros recálculos.

        Um filete preso a um nome provisório quebra quando a peça muda de tamanho.
        """
        corpo, anterior = self._corpo(doc), None
        for _ in range(6):
            nomes = dict(corpo.Tip.Shape.ElementMap)
            if nomes == anterior:
                return
            anterior = nomes
            for etapa in corpo.Group:
                etapa.touch()
            doc.recompute()

    @staticmethod
    def _escolher_bordas(forma, direcao, lado, pontos):
        caixa, achadas = forma.BoundBox, []
        for i, borda in enumerate(forma.Edges, 1):
            faces = forma.ancestorsOfType(borda, Part.Face)
            if len(faces) < 2 or faces[0].isSame(faces[1]):
                continue  # emenda de cilindro, não é borda de verdade
            meio = borda.valueAt((borda.FirstParameter + borda.LastParameter) / 2)
            a, b = (f.normalAt(*f.Surface.parameter(meio)) for f in faces[:2])
            if a.cross(b).Length < 1e-3 and a.dot(b) > 0:
                continue  # as faces já se encontram lisas
            curva = borda.Curve
            if direcao == "circular":
                serve = isinstance(curva, Part.Circle)
            elif direcao in ("x", "y", "z"):
                serve = isinstance(curva, Part.Line) and curva.Direction.cross(_EIXOS[direcao.upper()]).Length < 1e-6
            elif direcao == "qualquer":
                serve = True
            else:
                raise ErroFerramenta(f"Direção '{direcao}' inválida.")
            if serve and lado != "qualquer":
                if lado not in _LADOS:
                    raise ErroFerramenta(f"Lado '{lado}' inválido.")
                perto, extremo = _LADOS[lado]
                serve = abs(getattr(borda.BoundBox, perto) - getattr(caixa, extremo)) < 1e-4
            if serve:
                achadas.append((f"Edge{i}", borda))
        if not achadas:
            raise ErroFerramenta("Nenhuma borda atende a esses filtros.")
        if not pontos:
            return [n for n, _ in achadas]
        nomes = []
        for ponto in pontos:
            distancia, nome = min((b.distToShape(Part.Vertex(ponto))[0], n) for n, b in achadas)
            if distancia > 0.5:
                raise ErroFerramenta(
                    f"Não há borda em X {_numero(ponto.x)}, Y {_numero(ponto.y)}, Z {_numero(ponto.z)}; "
                    f"a mais próxima está a {_numero(distancia)} mm.")
            nomes.append(nome)
        return list(dict.fromkeys(nomes))

    @staticmethod
    def _entradas(corte):
        """[(centro, direção)] de cada furo de um Pocket ou Hole."""
        perfil = corte.Profile[0] if corte.Profile else None
        if perfil is None or perfil.TypeId != "Sketcher::SketchObject":
            return []
        normal = perfil.Placement.Rotation.multVec(App.Vector(0, 0, 1))
        direcao = normal if corte.Reversed else -normal
        return [(a.Curve.Center, direcao) for a in perfil.Shape.Edges
                if isinstance(a.Curve, Part.Circle) and a.isClosed()]

    @classmethod
    def _cilindros(cls, corte, caixa):
        """[(centro, cilindro)] do espaço que cada furo ocupa. Vazio se não for um corte conhecido."""
        broca = corte.TypeId == "PartDesign::Hole"
        if not broca and corte.TypeId != "PartDesign::Pocket":
            return []
        tipo = corte.DepthType if broca else corte.Type
        if tipo not in ("ThroughAll", "Length", "Dimension"):
            return []
        raios = [a.Curve.Radius for a in corte.Profile[0].Shape.Edges
                 if isinstance(a.Curve, Part.Circle) and a.isClosed()] if corte.Profile else []
        cilindros = []
        for (centro, direcao), raio in zip(cls._entradas(corte), raios):
            if broca:
                raio = corte.Diameter.Value / 2
            simetrico = not broca and corte.SideType == "Symmetric"
            if tipo == "ThroughAll":
                altura = caixa.Center.distanceToPoint(centro) + caixa.DiagonalLength
                recuo = altura if simetrico else 0
                altura += recuo
            else:
                altura = (corte.Depth if broca else corte.Length).Value
                recuo = altura / 2 if simetrico else 0
            cilindros.append((centro, Part.makeCylinder(raio, altura, centro - direcao * recuo, direcao)))
        return cilindros

    @staticmethod
    def _copias(etapa):
        """Funções que levam uma forma do original para cada cópia, só nos eixos da origem."""
        def papel(referencia):
            return getattr(referencia[0], "Role", "") if referencia else ""

        if etapa.TypeId == "PartDesign::Mirrored":
            eixo = next((e for e, plano in _ESPELHOS.items() if plano == papel(etapa.MirrorPlane)), None)
            return [lambda f: f.mirror(App.Vector(), _EIXOS[eixo])] if eixo else []
        linear = etapa.TypeId == "PartDesign::LinearPattern"
        eixo = papel(etapa.Direction if linear else etapa.Axis)[:1]
        if eixo not in _EIXOS:
            return []
        n, sinal = etapa.Occurrences, -1 if etapa.Reversed else 1
        if etapa.Mode == "Spacing":
            passo = etapa.Offset.Value
        elif linear:
            passo = etapa.Length.Value / max(n - 1, 1)
        else:
            passo = etapa.Angle.Value / (n if abs(etapa.Angle.Value) >= 360 else max(n - 1, 1))
        lugares = []
        for i in range(1, n):
            if linear:
                lugar = App.Placement(_EIXOS[eixo] * (sinal * passo * i), App.Rotation())
            else:
                lugar = App.Placement(App.Vector(), App.Rotation(_EIXOS[eixo], sinal * passo * i))
            lugares.append(lambda f, m=lugar.toMatrix(): f.transformed(m, True))
        return lugares

    def _furos(self, doc, etapas=None):
        """Devolve (total de furos, [(identificação, centro)] dos que não tiram material)."""
        total, fora = 0, []
        for etapa in etapas or self._corpo(doc).Group:
            base = getattr(etapa, "BaseFeature", None)
            if base is None or base.Shape.isNull():
                continue
            caixa = base.Shape.BoundBox
            if etapa.TypeId in ("PartDesign::LinearPattern", "PartDesign::PolarPattern", "PartDesign::Mirrored"):
                originais = [c for o in etapa.Originals for c in self._cilindros(o, caixa)]
                furos = [(copiar(Part.Vertex(centro)).Vertexes[0].Point, copiar(cilindro))
                         for copiar in self._copias(etapa) for centro, cilindro in originais]
            else:
                furos = self._cilindros(etapa, caixa)
            for i, (centro, cilindro) in enumerate(furos):
                total += 1
                if cilindro.common(base.Shape).Volume < 1e-6:
                    fora.append(((etapa.Name, i), centro))
        return total, fora

    @staticmethod
    def _dizer_fora(fora):
        lugares = "; ".join(f"X {_numero(c.x)}, Y {_numero(c.y)}, Z {_numero(c.z)}" for _, c in fora[:4])
        return ("fica fora da peça o furo em " if len(fora) == 1 else "ficam fora da peça os furos em ") + lugares + "."

    def estado(self):
        """Situação atual, incluindo o que o usuário mudou à mão. Vazio sem peça."""
        try:
            doc = self._doc()
            parametros = self._parametros(doc)
            if self.adotada:
                medidas = ", ".join(f"{n}={_numero(v)}" for n, (v, _) in parametros.items())
                return existente.descrever(doc, self._corpo_nome, self._selecao(doc)) + (
                    f"\nParâmetros da planilha: {medidas}." if medidas else "")
        except Exception:
            return ""
        etapas = [f"{o.Name} ({o.TypeId.split('::')[1]})" for o in self._corpo(doc).Group]
        return (
            "Parâmetros: " + (", ".join(f"{n}={_numero(v)}" for n, (v, _) in parametros.items()) or "nenhum")
            + ". Etapas: " + (", ".join(etapas) or "nenhuma") + ".")

    @staticmethod
    def _id(nome):
        limpo = unicodedata.normalize("NFKD", str(nome)).encode("ascii", "ignore").decode()
        limpo = re.sub(r"\W+", "_", limpo).strip("_")[:40]
        return limpo if limpo and not limpo[0].isdigit() else "Etapa_" + limpo

    def _novo_esboco(self, doc, nome, plano, deslocamento):
        if plano not in _PLANOS:
            raise ErroFerramenta(f"Plano '{plano}' inválido.")
        corpo = self._corpo(doc)
        base = next(f for f in corpo.Origin.OriginFeatures if f.Role == _PLANOS[plano])
        esboco = corpo.newObject("Sketcher::SketchObject", self._id(nome))
        esboco.Label = str(nome)[:80]
        esboco.AttachmentSupport = [(base, "")]
        esboco.MapMode = "FlatFace"
        expressao, valor = traduzir(deslocamento, self._parametros(doc))
        if valor or not str(deslocamento).strip().lstrip("-").replace(".", "").isdigit():
            esboco.setExpression(".AttachmentOffset.Base.z", expressao)
        return esboco

    def _medida(self, doc, objeto, propriedade, texto):
        expressao, valor = traduzir(texto, self._parametros(doc))
        if valor <= 0:
            raise ErroFerramenta(f"A medida '{texto}' precisa ser maior que zero.")
        setattr(objeto, propriedade, valor)
        objeto.setExpression(propriedade, expressao)

    @staticmethod
    def _selecao(doc):
        if not App.GuiUp:
            return []
        import FreeCADGui as Gui

        return [f"{x.ObjectName} {' '.join(x.SubElementNames)}".strip() for x in Gui.Selection.getSelectionEx(doc.Name)]

    @staticmethod
    def _ruins(doc):
        return {o.Label for o in doc.Objects if "Invalid" in o.State or "Error" in o.State}

    def _recalcular(self, doc):
        ligacoes = existente.guardar_ligacoes(doc)
        doc.recompute()
        for _ in range(4):  # consertar uma etapa pode revelar a próxima
            if not existente.consertar_ligacoes(ligacoes):
                break
            doc.recompute()
        ruins = sorted(self._ruins(doc) - self._ruins_antes)
        if ruins:
            raise ErroFerramenta("O FreeCAD acusou erro em: " + ", ".join(ruins) + ".")

    @staticmethod
    def _conferir_restricoes(esboco):
        if esboco.solve() != 0:
            raise ErroFerramenta("As medidas do esboço se contradizem.")
        if not esboco.FullyConstrained:
            raise ErroFerramenta("O esboço ficou com medidas em aberto.")

    def _corpo_solido(self, doc):
        """Válida e sem soltar partes. Peça que já tinha partes separadas pode continuar assim."""
        forma = self._forma(doc)
        return not forma.isNull() and forma.isValid() and 1 <= len(forma.Solids) <= self._solidos_antes

    def _aceitavel(self, doc):
        """Como _corpo_solido, mas deixa consertar aos poucos uma peça que já estava com defeito."""
        forma = self._forma(doc)
        if self._defeito_antes and not forma.isNull() and not forma.isValid():
            return 1 <= len(forma.Solids) <= self._solidos_antes
        return self._corpo_solido(doc)

    @staticmethod
    def _dizer_defeito(doc):
        etapa = existente.origem_do_defeito(doc)
        return "" if etapa is None else (
            f"A peça ainda está com defeito, que começa em '{etapa.Name}'. Conserte ou remova essa etapa antes de "
            "somar outras.")

    def _conferir_solido(self, doc):
        if not self._corpo_solido(doc):
            if self._defeito_antes:
                raise ErroFerramenta(self._dizer_defeito(doc) or "A peça já estava com defeito antes desta etapa.")
            raise ErroFerramenta("Sobrou uma parte solta ou a forma ficou inválida: as partes precisam se tocar.")

    def _volume(self, doc):
        forma = self._forma(doc)
        return 0.0 if forma.isNull() else forma.Volume

    def _resumo(self, doc, etapa=None):
        forma = self._forma(doc)
        c = forma.BoundBox
        inicio = f"'{etapa.Name}' pronto. " if etapa else ""
        return (
            f"{inicio}Peça: {_numero(c.XLength)} x {_numero(c.YLength)} x {_numero(c.ZLength)} mm, "
            f"volume {_numero(forma.Volume)} mm³. "
            f"X {_numero(c.XMin)} a {_numero(c.XMax)}, Y {_numero(c.YMin)} a {_numero(c.YMax)}, "
            f"Z {_numero(c.ZMin)} a {_numero(c.ZMax)}.")

    def _tamanho(self, doc):
        c = self._forma(doc).BoundBox
        return f"Tamanho: {_numero(c.XLength)} x {_numero(c.YLength)} x {_numero(c.ZLength)} mm".replace(".", ",")

    def mostrar(self, girar=False):
        """Enquadra a peça na tela."""
        if not App.GuiUp or self._documento not in App.listDocuments():
            return
        import FreeCADGui as Gui

        vista = Gui.getDocument(self._documento).ActiveView
        if hasattr(vista, "fitAll") and not self.adotada:  # na peça do usuário, a vista é dele
            if girar:
                vista.viewIsometric()
            vista.fitAll()

    def _captura(self, doc):
        if not App.GuiUp:
            return None
        import FreeCADGui as Gui

        vista = Gui.getDocument(doc.Name).ActiveView
        if not hasattr(vista, "saveImage"):
            return None
        camera = vista.getCamera()
        vista.fitAll()
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "peca.png"
            vista.saveImage(str(arquivo), 800, 600, "White")
            if self.adotada:
                vista.setCamera(camera)
            return base64.standard_b64encode(arquivo.read_bytes()).decode()


class _Desenho:
    """Desenha formas restritas por expressões."""

    def __init__(self, esboco, parametros):
        self.esboco = esboco
        self.parametros = parametros

    def _positiva(self, texto):
        expressao, valor = traduzir(texto, self.parametros)
        if valor <= 0:
            raise ErroFerramenta(f"A medida '{texto}' precisa ser maior que zero.")
        return expressao, valor

    def _restringir(self, *args):
        return self.esboco.addConstraint(Sketcher.Constraint(*args))

    def _cota(self, tipo, *args, expressao):
        self.esboco.setExpression(f"Constraints[{self._restringir(tipo, *args)}]", expressao)

    def _posicionar(self, geo, ponto, x, y):
        """Prende um ponto à origem; (0, 0) literal vira coincidência."""
        (ex, vx), (ey, vy) = x, y
        if ex == ey == "(0 * 1 mm)":
            self._restringir("Coincident", geo, ponto, -1, 1)
            return
        for tipo, expressao, valor, eixo in (("DistanceX", ex, vx, -2), ("DistanceY", ey, vy, -1)):
            if expressao == "(0 * 1 mm)":
                self._restringir("PointOnObject", geo, ponto, eixo)
            else:
                self._cota(tipo, -1, 1, geo, ponto, valor, expressao=expressao)

    def _contorno(self, pontos):
        vetores = [App.Vector(x, y, 0) for x, y in pontos]
        n = len(vetores)
        ids = [
            self.esboco.addGeometry(Part.LineSegment(vetores[i], vetores[(i + 1) % n]), False) for i in range(n)]
        for i in range(n):
            self._restringir("Coincident", ids[i], 2, ids[(i + 1) % n], 1)
        return ids

    def circulo(self, centro_x, centro_y, diametro):
        x, y = traduzir(centro_x, self.parametros), traduzir(centro_y, self.parametros)
        expressao, valor = self._positiva(diametro)
        geo = self.esboco.addGeometry(
            Part.Circle(App.Vector(x[1], y[1], 0), App.Vector(0, 0, 1), valor / 2), False)
        self._cota("Diameter", geo, valor, expressao=expressao)
        self._posicionar(geo, 3, x, y)

    def retangulo(self, centro_x, centro_y, largura, altura):
        x, y = traduzir(centro_x, self.parametros), traduzir(centro_y, self.parametros)
        (el, l), (ea, a) = self._positiva(largura), self._positiva(altura)
        cx, cy = x[1], y[1]
        g = self._contorno([
            (cx - l / 2, cy - a / 2), (cx + l / 2, cy - a / 2), (cx + l / 2, cy + a / 2), (cx - l / 2, cy + a / 2)])
        for tipo, i in (("Horizontal", 0), ("Vertical", 1), ("Horizontal", 2), ("Vertical", 3)):
            self._restringir(tipo, g[i])
        self._cota("DistanceX", g[0], 1, g[0], 2, l, expressao=el)
        self._cota("DistanceY", g[1], 1, g[1], 2, a, expressao=ea)
        centro = self.esboco.addGeometry(Part.Point(App.Vector(cx, cy, 0)), True)
        self._restringir("Symmetric", g[0], 1, g[1], 2, centro, 1)
        self._posicionar(centro, 1, x, y)

    def poligono(self, pontos):
        if len(pontos) < 3:
            raise ErroFerramenta("Um polígono precisa de 3 pontos ou mais.")
        medidas = [(traduzir(p["x"], self.parametros), traduzir(p["y"], self.parametros)) for p in pontos]
        ids = self._contorno([(x[1], y[1]) for x, y in medidas])
        for geo, (x, y) in zip(ids, medidas):
            self._posicionar(geo, 1, x, y)
