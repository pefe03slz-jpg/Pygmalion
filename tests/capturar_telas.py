"""Abre o painel num FreeCAD isolado, com a API falsa, e salva as telas em docs/telas.

Uso: scripts/capturar_telas.ps1
"""
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path

RAIZ = Path(os.environ["PYGMALION_RAIZ"])
SAIDA = RAIZ / "docs" / "telas"
sys.path[:0] = [str(RAIZ / "tests"), str(RAIZ / "addon" / "Pygmalion")]

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets


def rodar():
    from api_falsa import PERGUNTAS, PLANO_CHAPA, ROTEIRO_COM_PLANO, ApiFalsa
    from pygmalion import agy, claude_code, conectar, config, painel, voz
    from pygmalion.provedores.claude import ClaudeProvedor

    config.RAIZ = Path(os.environ["PYGMALION_TEMP"])  # nunca toca no .env real
    api = ApiFalsa(ROTEIRO_COM_PLANO + [401], atraso=0.02)

    def criar(chave, modelo):
        return ClaudeProvedor(chave, modelo, endereco=api.endereco)

    def esperar(ms):
        laco = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(ms, laco.quit)
        laco.exec_() if hasattr(laco, "exec_") else laco.exec()

    def foto(alvo, nome):
        esperar(250)
        alvo.grab().save(str(SAIDA / f"{nome}.png"))

    janela = Gui.getMainWindow()
    janela.showNormal()
    janela.resize(1360, 820)
    Gui.activateWorkbench("PartDesignWorkbench")
    dock = painel.criar_dock(janela, criar)
    p = dock.widget()
    esperar(800)
    foto(p, "0-privacidade")
    p._ao_ler_privacidade()
    p.abrir_config()
    p._salvar_config()
    foto(p, "1-ajustes")
    p._campos["claude"].setText("chave-de-teste")
    p._salvar_config()
    foto(p, "2-inicio")
    p._entrada.setPlainText(painel.EXEMPLOS[0])
    p._ao_enviar()
    for _ in range(800):  # a primeira resposta espera a biblioteca da API carregar
        esperar(50)
        if p._cartao and not p._ocupado:
            break
    # Sem a peça, as fotos da janela mostrariam os arquivos recentes do usuário.
    assert p._cartao and not p._ocupado, "o plano não chegou"
    foto(p, "2b-plano")  # só o painel: a tela inicial mostra os arquivos recentes do usuário
    p._ao_aprovar(True)
    for _ in range(200):
        esperar(50)
        if p._esperando and p._esperando["nome"] == "definir_parametros":
            break
        if p._esperando:
            p._ao_confirmar("fazer")
    foto(p, "2c-confirmar-etapa")
    p._ao_confirmar("todas")
    for _ in range(200):
        esperar(50)
        if len(p._etapas) == 4:
            break
    assert App.ActiveDocument, "a peça não foi criada"
    foto(janela, "3-montando")
    for _ in range(400):
        esperar(50)
        if not p._ocupado:
            break
    foto(janela, "4-pronta")
    foto(p, "4b-painel-pronto")
    p._ao_desfazer()
    foto(janela, "4c-desfeita")
    p._entrada.setPlainText("Aumenta o furo para 20 mm")
    p._ao_enviar()
    for _ in range(200):
        esperar(50)
        if not p._ocupado:
            break
    foto(p, "5-erro")

    conectar.antigravity_conectado = lambda: False
    agy.comando = lambda: None

    # Modo MCP: um cliente de verdade inicia o servidor, como o Antigravity faria.
    App.closeDocument(p._oficina._doc().Name)
    p.trocar_modo("mcp")
    p.escolher_provedor("antigravity")
    p._pedindo = True  # como se o pedido fosse do painel
    p._mostrar_cartao("perguntar_medidas", PERGUNTAS)
    p._pedindo = False
    p._ligado, agy.comando = True, lambda: ["agy"]
    p._mostrar_conexao()
    foto(p, "2d-perguntas")
    p._ligado, agy.comando = False, lambda: None
    p._mostrar_conexao()
    p.nova_conversa_mcp()

    class GravadorFalso:
        nivel = 0.1
        iniciar = parar = lambda self: b""
        gravando = lambda self: True

    voz.Gravador, voz.transcrever = GravadorFalso, lambda som: "Chapa de 80 x 50 x 10 mm, furo de 12 mm no centro."
    p._ligado, agy.comando = True, lambda: ["agy"]
    p._mostrar_conexao()
    voz.pronta = lambda: False
    p._ditado_mcp.alternar()
    foto(p, "16-voz-baixar")
    voz.pronta = lambda: True
    p._ditado_mcp.alternar()
    esperar(2200)
    foto(p, "17-voz-ouvindo")
    p._ditado_mcp.alternar()
    esperar(500)
    foto(p, "18-voz-texto")
    p._entrada_mcp.clear()
    p._ligado, agy.comando = False, lambda: None
    p._mostrar_conexao()
    foto(p, "6-mcp-sem-conexao")
    claude_code.comando = lambda: ["claude"]
    agy.comando = lambda: ["agy"]
    p.trocar_modo("mcp")
    foto(p, "20-provedores")
    agy.comando = lambda: None
    p.escolher_provedor("claude")
    foto(p, "19-claude")
    p.escolher_provedor("antigravity")
    p.nova_conversa_mcp()
    p._mostrar_cartao("propor_plano", PLANO_CHAPA)
    p._ao_aprovar(False)
    p._limpar_lista_mcp()
    cliente = subprocess.Popen(
        [str(Path(App.getHomePath()) / "bin" / "python.exe"), str(RAIZ / "tests" / "cliente_mcp.py"), "5"],
        stdout=subprocess.PIPE, text=True)
    for _ in range(300):
        esperar(50)
        if p._visto.isValid() and p._cliente:
            break
    esperar(1200)
    foto(p, "7-mcp-conectado")
    for _ in range(400):
        esperar(20)
        if p._lista_mcp.count() == 6 and p._ocupado:
            break
    foto(janela, "8-mcp-montando")
    for _ in range(200):
        esperar(50)
        if p._lista_mcp.count() == 7 and not p._ocupado:
            break
    foto(p, "9-mcp-pronto")
    for _ in range(300):
        esperar(50)
        if cliente.poll() is not None:
            break
    saidas = json.loads(cliente.communicate(timeout=5)[0])[1]
    assert len(saidas) == 6 and not any(s["erro"] for s in saidas), saidas
    assert saidas[-1]["tipos"] == ["text", "image"], saidas[-1]
    p.desligar()
    api.fechar()


def principal():
    try:
        rodar()
        resultado = "ok"
    except Exception:
        resultado = traceback.format_exc()
    (Path(os.environ["PYGMALION_TEMP"]) / "resultado.txt").write_text(resultado, encoding="utf-8")
    for nome in list(App.listDocuments()):
        App.closeDocument(nome)
    os._exit(0)


QtCore.QTimer.singleShot(3000, principal)
