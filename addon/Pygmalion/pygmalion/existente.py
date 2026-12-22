"""Leitura e mudança de peças que já existem, feitas ou não pelo Pygmalion."""
import FreeCAD as App
import Part

from .expressoes import traduzir

LIMITE_TEXTO = 9000
_COTAS = ("Distance", "DistanceX", "DistanceY", "Radius", "Diameter", "Angle")
_MEDIDAS = ("Length", "Length2", "Width", "Height", "Radius", "Radius1", "Radius2", "Size", "Diameter", "Depth",
            "HoleCutDiameter", "HoleCutDepth", "Offset", "Occurrences", "Angle", "Thickness", "Value")
_IGNORAR = ("App::Origin", "App::Line", "App::Plane", "App::Point")


class ErroPeca(Exception):
    """Mensagem útil para a IA corrigir a chamada."""


def numero(v):
    return f"{round(v, 4) + 0.0:.4f}".rstrip("0").rstrip(".")


def corpo_de(o):
    return next((p for p in o.InList if p.TypeId == "PartDesign::Body" and o in p.Group), None)


def tem_solido(doc):
    return any(s for s in pecas(doc))


def pecas(doc):
    """Corpos e sólidos soltos, sem as etapas internas."""
    achadas = []
    for o in doc.Objects:
        forma = getattr(o, "Shape", None)
        if forma is None or o.TypeId in _IGNORAR or o.TypeId.startswith("Sketcher") or corpo_de(o):
            continue
        if o.TypeId in ("App::Part", "App::Link") or any(
                hasattr(p, "Shape") and p.TypeId.startswith("Part") for p in o.InList):
            continue  # agrupador, ou já usado dentro de outra peça
        if not forma.isNull() and forma.Solids:
            achadas.append(o)
    return achadas


def forma_toda(doc):
    formas = []
    for o in pecas(doc):
        forma = o.Shape.copy()
        pai = o.getParentGeoFeatureGroup()
        if pai is not None:
            forma.Placement = pai.getGlobalPlacement() * forma.Placement
        formas.append(forma)
    return formas[0] if len(formas) == 1 else Part.makeCompound(formas)


def origem_do_defeito(doc):
    """Primeira etapa com a forma inválida. As seguintes só herdam o defeito dela."""
    for peca in pecas(doc):
        for o in [*getattr(peca, "Group", []), peca]:
            forma = getattr(o, "Shape", None)
            if o.TypeId.startswith("Part") and forma is not None and not forma.isNull() and not forma.isValid():
                return o
    return None


def _base(o):
    """Placement do que contém o objeto."""
    pai = corpo_de(o) or o.getParentGeoFeatureGroup()
    return pai.getGlobalPlacement() if pai is not None else App.Placement()


def caixa(o):
    """Limites no espaço do documento. De uma etapa, só o que ela acrescenta ou tira."""
    forma = getattr(o, "AddSubShape", None) if corpo_de(o) else None
    forma = (forma if forma is not None and not forma.isNull() else o.Shape).copy()
    if forma.isNull():
        raise ErroPeca(f"'{o.Name}' não tem forma.")
    forma.Placement = _base(o) * forma.Placement
    return forma.optimalBoundingBox(False, False)


def _limites(c):
    return ", ".join(f"{e} {numero(getattr(c, e + 'Min'))} a {numero(getattr(c, e + 'Max'))}" for e in "XYZ")


def objeto(doc, nome):
    o = doc.getObject(str(nome))
    if o is None:
        iguais = [x for x in doc.Objects if x.Label == str(nome)]
        o = iguais[0] if len(iguais) == 1 else None
    if o is None:
        raise ErroPeca(f"Não achei '{nome}'. Use os nomes que aparecem em ler_peca.")
    return o


# --- leitura -------------------------------------------------------------------

def _descrever(o):
    nome = o.Name + (f" (chamado '{o.Label}')" if o.Label != o.Name else "")
    partes = [f"{nome}: {o.TypeId.split('::')[-1]}"]
    expressoes = dict(getattr(o, "ExpressionEngine", []))
    if o.TypeId == "Sketcher::SketchObject":
        apoio = "; ".join(f"{a.Name}{' ' + ','.join(s for s in subs if s) if any(subs) else ''}"
                          for a, subs in o.AttachmentSupport)
        cotas = []
        for i, c in enumerate(o.Constraints):
            if c.Type in _COTAS and c.Driving:
                valor = c.Value * 57.29577951308232 if c.Type == "Angle" else c.Value
                ligada = next((v for k, v in expressoes.items() if k.lstrip(".") in (
                    f"Constraints[{i}]", f"Constraints.{c.Name}")), "")
                cotas.append(f"cota{i}{' ' + c.Name if c.Name else ''} {c.Type}={numero(valor)}"
                             + (f" (ligada a {ligada})" if ligada else ""))
        partes.append(f"apoiado em {apoio or 'nada'}, {len(o.Geometry)} linhas/curvas")
        if cotas:
            partes.append("medidas: " + ", ".join(cotas[:40]))
    else:
        for p in _MEDIDAS:
            if p in o.PropertiesList and (p != "Length2" or getattr(o, "SideType", "") == "Two sides"):
                valor = getattr(o, p)
                valor = getattr(valor, "Value", valor)
                if isinstance(valor, (int, float)):
                    ligada = expressoes.get(p) or expressoes.get("." + p)
                    partes.append(f"{p}={numero(valor)}" + (f" (ligada a {ligada})" if ligada else ""))
        if getattr(o, "Profile", None):
            partes.append(f"perfil {o.Profile[0].Name}")
        if "Type" in o.PropertiesList and isinstance(o.Type, str) and o.Type != "Length":
            partes.append(f"tipo {o.Type}")
        if hasattr(o, "Shape") and not o.Shape.isNull():
            partes.append(_limites(caixa(o)))
    return ", ".join(partes)


def descrever(doc, corpo_atual, selecao=()):
    linhas = [f"Documento '{doc.Label}'. Limites em mm, no espaço do documento."]
    for peca in pecas(doc):
        solidos = len(peca.Shape.Solids)
        partes = f", {solidos} partes separadas" if solidos > 1 else ""
        if peca.TypeId != "PartDesign::Body":
            linhas.append(f"Sólido {_descrever(peca)}{partes}")
            continue
        atual = " (corpo em uso)" if peca.Name == corpo_atual and len(pecas(doc)) > 1 else ""
        linhas.append(f"Corpo {peca.Name} (chamado '{peca.Label}'){atual}: {_limites(caixa(peca))}{partes}. Etapas:")
        linhas += [f"- {_descrever(o)}" for o in peca.Group if o.TypeId not in _IGNORAR]
    defeito = origem_do_defeito(doc)
    if defeito is not None:
        linhas.insert(1, f"Atenção: a forma está com defeito a partir de '{defeito.Name}'. As etapas seguintes só herdam "
                         "o defeito. Conserte ou remova essa etapa antes de somar outras.")
    if selecao:
        linhas.append("Selecionado pelo usuário na tela: " + ", ".join(selecao[:10]))
    texto = "\n".join(linhas)
    return texto if len(texto) <= LIMITE_TEXTO else texto[:LIMITE_TEXTO] + "\n(lista cortada: peça grande demais)"


# --- mudanças ------------------------------------------------------------------

def mudar_medida(o, medida, valor, parametros):
    """Muda uma propriedade ou a cota de um esboço. Devolve (antes, depois)."""
    expressoes = {k.lstrip("."): v for k, v in getattr(o, "ExpressionEngine", [])}
    if o.TypeId == "Sketcher::SketchObject":
        indice = next((i for i, c in enumerate(o.Constraints) if c.Type in _COTAS and c.Driving
                       and medida in (f"cota{i}", c.Name or None)), None)
        if indice is None:
            raise ErroPeca(f"O esboço '{o.Name}' não tem a medida '{medida}'. Veja as cotas em ler_peca.")
        cota = o.Constraints[indice]
        caminhos = (f"Constraints[{indice}]", f"Constraints.{cota.Name}")
        angulo, inteiro = cota.Type == "Angle", False
        antes = cota.Value * 57.29577951308232 if angulo else cota.Value
    else:
        if medida not in _MEDIDAS or medida not in o.PropertiesList:
            raise ErroPeca(f"'{o.Name}' não tem a medida '{medida}'.")
        atual = getattr(o, medida)
        caminhos, inteiro = (medida,), isinstance(atual, int)
        angulo = medida == "Angle"
        antes = getattr(atual, "Value", atual)
    ligada = next((expressoes[c] for c in caminhos if c in expressoes), None)
    if ligada:
        raise ErroPeca(f"Essa medida está ligada a '{ligada}'. Mude a origem dela, por exemplo com definir_parametros.")
    expressao, novo = traduzir(valor, parametros, dimensao=0 if angulo or inteiro else 1)
    if not angulo and novo <= 0:
        raise ErroPeca("A medida precisa ser maior que zero.")
    if inteiro and novo != int(novo):
        raise ErroPeca("Essa medida é uma quantidade: use um número inteiro.")
    if o.TypeId == "Sketcher::SketchObject":
        o.setDatum(indice, App.Units.Quantity(f"{novo} {'deg' if angulo else 'mm'}"))
    else:
        setattr(o, medida, int(novo) if inteiro else novo)
    if any(p in str(valor) for p in parametros) and not angulo:
        o.setExpression(caminhos[0], expressao)
    return antes, novo


def _movel(o):
    """O objeto cuja posição comanda a etapa."""
    if o.TypeId == "PartDesign::Body" or not corpo_de(o):
        alvo = o
    elif o.TypeId == "Sketcher::SketchObject":
        alvo = o
    else:
        alvo = o.Profile[0] if getattr(o, "Profile", None) else o if hasattr(o, "AttachmentOffset") else None
    if alvo is None or not hasattr(alvo, "Placement"):
        raise ErroPeca(f"'{o.Name}' acompanha outra etapa e não se move sozinha. Mova a etapa de onde ela nasce.")
    presas = [k for k, _ in getattr(alvo, "ExpressionEngine", []) if "Placement" in k or "AttachmentOffset" in k]
    if presas:
        raise ErroPeca(f"A posição de '{alvo.Name}' está ligada a uma fórmula. Mude a fórmula ou o parâmetro dela.")
    return alvo


def mover(objetos, transformacao):
    """Aplica um Placement, no espaço do documento, aos objetos."""
    for alvo in dict.fromkeys(_movel(o) for o in objetos):
        base, atual = _base(alvo), alvo.Placement
        novo = base.inverse() * transformacao * base * atual
        if getattr(alvo, "MapMode", "Deactivated") != "Deactivated":
            alvo.AttachmentOffset = alvo.AttachmentOffset * atual.inverse() * novo
        else:
            alvo.Placement = novo


def juntar_caixas(objetos):
    total = App.BoundBox()
    for o in objetos:
        total.add(caixa(o))
    return total


def deslocamento(regra, eixo, c, ref, parametros):
    """Quanto andar num eixo para cumprir a regra."""
    menor, maior = getattr(c, eixo + "Min"), getattr(c, eixo + "Max")
    regra = str(regra).strip()
    if regra in ("centro", "encostar_antes", "encostar_depois", "alinhar_inicio", "alinhar_fim"):
        if ref is None:
            raise ErroPeca(f"A regra '{regra}' precisa de uma referência.")
        r_menor, r_maior = getattr(ref, eixo + "Min"), getattr(ref, eixo + "Max")
        return {"centro": (r_menor + r_maior - menor - maior) / 2, "encostar_antes": r_menor - maior,
                "encostar_depois": r_maior - menor, "alinhar_inicio": r_menor - menor,
                "alinhar_fim": r_maior - maior}[regra]
    return traduzir(regra, parametros)[1]


# --- nomes de bordas e faces ------------------------------------------------------

def guardar_ligacoes(doc):
    """Bordas e faces usadas por filetes, chanfros e apoios, para consertar se o FreeCAD perder os nomes."""
    guardadas = []
    for o in doc.Objects:
        for prop in ("Base", "AttachmentSupport"):
            if prop not in o.PropertiesList or (prop == "Base" and not o.TypeId.startswith("PartDesign::")):
                continue
            valor = getattr(o, prop)
            lista = valor if isinstance(valor, list) else [valor] if isinstance(valor, tuple) else []
            itens = [(a, tuple(s for s in subs if s)) for a, subs in lista if hasattr(a, "Shape")]
            if any(s.startswith(("Edge", "Face", "Vertex")) for _, subs in itens for s in subs):
                contas = [(len(a.Shape.Faces), len(a.Shape.Edges), len(a.Shape.Vertexes)) for a, _ in itens]
                guardadas.append((o, prop, isinstance(valor, list), itens, contas))
    return guardadas


def consertar_ligacoes(guardadas):
    """Refaz as ligações perdidas quando a forma de origem tem as mesmas faces e bordas. Devolve se mudou algo."""
    mudou = False
    for o, prop, era_lista, itens, contas in guardadas:
        if "?" not in str(getattr(o, prop)):
            continue
        if contas == [(len(a.Shape.Faces), len(a.Shape.Edges), len(a.Shape.Vertexes)) for a, _ in itens]:
            setattr(o, prop, itens if era_lista else (itens[0][0], list(itens[0][1])))
            mudou = True
    return mudou
