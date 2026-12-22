"""Traduz medidas como "largura/2 - 10" para expressões do FreeCAD.

Só aceita números, parâmetros da peça e + - * / ( ). O FreeCAD não soma um
comprimento com um número puro, então o tradutor acompanha a dimensão de cada
trecho e põe "mm" onde falta.
"""
import ast

_OPERADORES = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/"}


class ErroMedida(ValueError):
    pass


def traduzir(texto, parametros, prefixo="Parametros.", dimensao=1):
    """Devolve (expressão, valor). `parametros`: nome -> (valor, dimensão)."""
    texto = str(texto).strip().replace(",", ".")
    if not texto or len(texto) > 200:
        raise ErroMedida("Medida vazia ou longa demais.")
    try:
        arvore = ast.parse(texto, mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        raise ErroMedida(f"Não entendi a medida '{texto}'.") from None

    def visitar(no):  # -> (texto, valor, dimensão; None = número puro)
        if isinstance(no, ast.Constant) and type(no.value) in (int, float):
            return f"{no.value:.10g}", float(no.value), None
        if isinstance(no, ast.Name):
            if no.id not in parametros:
                conhecidos = ", ".join(parametros) or "nenhum"
                raise ErroMedida(f"O parâmetro '{no.id}' não existe. Existentes: {conhecidos}.")
            valor, dim = parametros[no.id]
            return prefixo + no.id, valor, dim
        if isinstance(no, ast.UnaryOp) and isinstance(no.op, (ast.USub, ast.UAdd)):
            t, v, d = visitar(no.operand)
            return (f"(-1 * {t})", -v, d) if isinstance(no.op, ast.USub) else (t, v, d)
        if isinstance(no, ast.BinOp) and type(no.op) in _OPERADORES:
            (te, ve, de), (td, vd, dd) = visitar(no.left), visitar(no.right)
            simbolo = _OPERADORES[type(no.op)]
            if simbolo in "+-":
                if de != dd:
                    if de is None:
                        te, de = _com_dimensao(te, dd), dd
                    elif dd is None:
                        td, dd = _com_dimensao(td, de), de
                    else:
                        raise ErroMedida(f"'{texto}' soma grandezas diferentes.")
                return f"({te} {simbolo} {td})", ve + vd if simbolo == "+" else ve - vd, de
            if simbolo == "/" and vd == 0:
                raise ErroMedida(f"'{texto}' divide por zero.")
            if de is None and dd is None:
                dim = None
            else:
                dim = (de or 0) + (dd or 0) * (1 if simbolo == "*" else -1)
            return f"({te} {simbolo} {td})", ve * vd if simbolo == "*" else ve / vd, dim
        raise ErroMedida(f"'{texto}' usa algo que não é permitido em medidas.")

    expressao, valor, dim = visitar(arvore)
    if dim is None:
        expressao = _com_dimensao(expressao, dimensao)
    elif dim != dimensao:
        esperado = "um comprimento em mm" if dimensao else "um número sem unidade"
        raise ErroMedida(f"'{texto}' deveria resultar em {esperado}.")
    return expressao, valor


def _com_dimensao(expressao, dim):
    if dim == 0:
        return expressao
    if dim == 1:
        return f"({expressao} * 1 mm)"
    raise ErroMedida("Não dá pra somar um número a uma área.")
