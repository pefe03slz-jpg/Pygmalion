"""Menu Pygmalion no topo do FreeCAD, ao lado de Ajuda."""
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import __version__

_menu = None
_dock = None


def painel():
    """Mostra o painel e devolve ele. Criado só no primeiro uso."""
    global _dock
    if _dock is None:
        from .painel import criar_dock

        _dock = criar_dock(Gui.getMainWindow())
    _dock.show()
    _dock.raise_()
    return _dock.widget()


def _sobre():
    QtWidgets.QMessageBox.about(
        Gui.getMainWindow(), "Sobre o Pygmalion",
        f"<b>Pygmalion {__version__}</b><p>Peças paramétricas no FreeCAD, feitas em conversa com uma IA.</p>")


def _criar_menu(janela):
    menu = QtWidgets.QMenu("Pygmalion", janela)
    menu.setObjectName("Pygmalion_Menu")
    for item in (
            ("Abrir painel", painel),
            None,
            ("API", lambda: painel().trocar_modo("api")),
            ("MCP", lambda: painel().trocar_modo("mcp")),
            None,
            ("Pedir pelo Claude Code…", lambda: painel().usar_claude_code()),
            ("Ajustes…", lambda: painel().abrir_config()),
            ("Sobre o Pygmalion", _sobre)):
        if item is None:
            menu.addSeparator()
        else:
            texto, acao = item
            menu.addAction(texto).triggered.connect(lambda _=False, a=acao: a())
    return menu


def _posicionar():
    """O FreeCAD remonta a barra ao trocar de bancada; o menu volta para depois de Ajuda."""
    barra = Gui.getMainWindow().menuBar()
    acoes = [a for a in barra.actions() if a is not _menu.menuAction()]
    # "&Help" é o nome interno, igual em qualquer idioma.
    ajuda = next((i for i, a in enumerate(acoes) if a.objectName() == "&Help"), len(acoes) - 1)
    seguinte = acoes[ajuda + 1] if ajuda + 1 < len(acoes) else None
    barra.insertAction(seguinte, _menu.menuAction())
    _menu.menuAction().setVisible(True)


def registrar():
    def iniciar():
        global _menu
        try:
            janela = Gui.getMainWindow()
            _menu = _criar_menu(janela)
            _posicionar()
            janela.workbenchActivated.connect(lambda _: QtCore.QTimer.singleShot(0, _posicionar))
        except Exception as erro:  # um defeito aqui não pode travar o FreeCAD
            App.Console.PrintError(f"Pygmalion não abriu: {erro}\n")

    QtCore.QTimer.singleShot(0, iniciar)
