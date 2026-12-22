"""Conduz um pedido: pergunta à IA, executa as etapas e devolve o resultado."""
from .esquemas import NOMES_CONVERSA, descrever
from .ferramentas import ErroFerramenta
from .provedores.base import ErroProvedor, Resultado

MAX_TURNOS = 40


def conduzir(provedor, texto, executar, avisar, parar, limite, pausa=0.6):
    """Roda fora da thread principal. Devolve "pronto", "parado" ou "limite".

    executar(nome, args) -> {"texto", "resumo"?, "imagem"?, "espera"?}; avisar(tipo, **dados) atualiza a tela.
    """
    # "espera" encerra o pedido: a próxima palavra é do usuário, por um cartão do painel.
    provedor.adicionar_usuario(texto)
    gasto = 0.0
    for numero in range(MAX_TURNOS):
        if gasto >= limite:
            return "limite"
        try:
            turno = provedor.proximo_turno(lambda t: avisar("texto", texto=t), parar)
        except ErroProvedor:
            if numero == 0:
                provedor.retirar_ultima()
            raise
        if turno is None:
            if numero == 0:
                provedor.retirar_ultima()
            return "parado"
        gasto += turno.custo
        avisar("gasto", valor=turno.custo)
        if not turno.chamadas:
            return "pronto"

        resultados, espera = [], False
        for chamada in turno.chamadas:
            # Toda chamada precisa de resposta, mesmo se o usuário parou.
            if parar.is_set():
                resultados.append(Resultado(chamada.id, "O usuário parou antes desta etapa.", erro=True))
                continue
            if espera:
                resultados.append(Resultado(chamada.id, "Espere a resposta do usuário.", erro=True))
                continue
            args = chamada.args if isinstance(chamada.args, dict) else {}
            na_peca = chamada.nome not in NOMES_CONVERSA
            if na_peca:
                avisar("etapa", id=chamada.id, titulo=descrever(chamada.nome, args))
            try:
                saida = executar(chamada.nome, args)
                resultados.append(Resultado(chamada.id, saida["texto"], imagem=saida.get("imagem")))
                espera = bool(saida.get("espera"))
                if na_peca:
                    avisar("etapa_ok", id=chamada.id, detalhe=saida.get("resumo", ""))
                    parar.wait(pausa)  # dá tempo de ver a peça mudar
            except ErroFerramenta as erro:
                resultados.append(Resultado(chamada.id, str(erro), erro=True))
                if na_peca:
                    avisar("etapa_erro", id=chamada.id, detalhe=str(erro))
        provedor.adicionar_resultados(resultados)
        if parar.is_set():
            return "parado"
        if espera:
            return "pronto"
    return "limite"
