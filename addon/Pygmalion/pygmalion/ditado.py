"""Botão do microfone: grava, transcreve e põe o texto no campo, para o usuário conferir e enviar."""
import threading

from PySide import QtCore, QtGui, QtWidgets

from . import voz
from .cartoes import rotulo


def icone_microfone(cor):
    """Desenhado na hora para acompanhar a cor do tema."""
    lado, escala = 20, 4  # 4x: nítido em telas de alta resolução
    imagem = QtGui.QPixmap(lado * escala, lado * escala)
    imagem.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(imagem)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.scale(escala, escala)
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(cor)
    p.drawRoundedRect(QtCore.QRectF(7, 1.5, 6, 10.5), 3, 3)
    p.setBrush(QtCore.Qt.NoBrush)
    p.setPen(QtGui.QPen(cor, 1.6, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
    p.drawArc(QtCore.QRectF(4, 4, 12, 11), 180 * 16, 180 * 16)
    p.drawLine(QtCore.QPointF(10, 15), QtCore.QPointF(10, 18.2))
    p.drawLine(QtCore.QPointF(6.8, 18.2), QtCore.QPointF(13.2, 18.2))
    p.end()
    return QtGui.QIcon(imagem)


class Ditado(QtWidgets.QWidget):
    """Linha de situação acima do rodapé. `botao` fica ao lado de Enviar."""

    _sinal = QtCore.Signal(str, object)

    def __init__(self, entrada):
        super().__init__()
        self._entrada = entrada
        self._gravador = None
        self.estado = ""
        self.botao = QtWidgets.QPushButton(objectName="topo")
        self._cancelar_download = threading.Event()
        self.botao.setIconSize(QtCore.QSize(18, 18))
        self.botao.setAccessibleName("Falar o pedido")
        self.botao.setToolTip("Fale o pedido. O texto aparece no campo para você conferir antes de enviar.")
        self.botao.setVisible(voz.disponivel())
        self.botao.clicked.connect(lambda _=False: self.alternar())
        self._texto = rotulo(nome="ajuda")
        self._barra = QtWidgets.QProgressBar()
        self._barra.setTextVisible(False)
        self._barra.setFixedHeight(6)
        self._sim = QtWidgets.QPushButton("Baixar", objectName="principal")
        self._sim.clicked.connect(lambda _=False: self._baixar())
        self._nao = QtWidgets.QPushButton("Cancelar", objectName="topo")
        self._nao.clicked.connect(lambda _=False: self.cancelar())
        botoes = QtWidgets.QHBoxLayout()
        botoes.addWidget(self._sim)
        botoes.addWidget(self._nao)
        botoes.addStretch(1)
        coluna = QtWidgets.QVBoxLayout(self)
        coluna.setContentsMargins(4, 2, 4, 2)
        coluna.setSpacing(5)
        coluna.addWidget(self._texto)
        coluna.addWidget(self._barra)
        coluna.addLayout(botoes)
        self._relogio = QtCore.QTimer(self)
        self._relogio.timeout.connect(self._acompanhar)
        self._tempo = QtCore.QElapsedTimer()
        self._sinal.connect(self._ao_sinal)
        self._mostrar("")

    def _mostrar(self, estado, texto=""):
        """Estados: vazio, oferta, baixando, ouvindo, transcrevendo e aviso."""
        self.estado = estado
        self._texto.setText(texto)
        self._barra.setVisible(estado in ("baixando", "ouvindo"))
        self._barra.setRange(0, 1000)
        self._barra.setValue(0)
        self._sim.setVisible(estado == "oferta")
        self._nao.setVisible(estado in ("oferta", "baixando", "ouvindo"))
        self._nao.setText("Agora não" if estado == "oferta" else "Cancelar")
        ouvindo = estado == "ouvindo"
        self.botao.setText("Terminei" if ouvindo else "")
        self.botao.setIcon(QtGui.QIcon() if ouvindo else icone_microfone(
            self.palette().color(QtGui.QPalette.ButtonText)))
        self.botao.setEnabled(estado not in ("baixando", "transcrevendo"))
        self.setVisible(bool(estado))

    def alternar(self):
        if self.estado == "ouvindo":
            return self._transcrever()
        if not voz.pronta():
            return self._mostrar(
                "oferta", f"Para falar, é preciso baixar o reconhecimento de voz uma vez ({voz.tamanho_mb()} MB). "
                          "Ele roda aqui: sua voz não sai do computador.")
        self._gravador = voz.Gravador()
        try:
            self._gravador.iniciar()
        except (voz.ErroVoz, OSError) as erro:
            self._gravador = None
            return self._mostrar("aviso", str(erro))
        self._mostrar("ouvindo", "Ouvindo… 0:00")
        self._tempo.start()
        self._relogio.start(100)

    def cancelar(self):
        if self.estado == "baixando":
            self._cancelar_download.set()
            self._texto.setText("Cancelando…")
            return
        self._soltar_microfone()
        self._mostrar("")

    def changeEvent(self, evento):
        if evento.type() in (QtCore.QEvent.PaletteChange, QtCore.QEvent.StyleChange) and self.estado != "ouvindo":
            self.botao.setIcon(icone_microfone(self.palette().color(QtGui.QPalette.ButtonText)))
        super().changeEvent(evento)

    def hideEvent(self, evento):
        # Painel fechado ou modo trocado: o microfone nunca fica aberto escondido.
        if self.estado == "ouvindo" and not evento.spontaneous():
            self.cancelar()
        super().hideEvent(evento)

    def _soltar_microfone(self):
        self._relogio.stop()
        gravador, self._gravador = self._gravador, None
        return gravador.parar() if gravador else b""

    def _acompanhar(self):
        if not self._gravador.gravando():
            return self._transcrever()  # chegou no tempo máximo
        s = self._tempo.elapsed() // 1000
        self._texto.setText(f"Ouvindo… {s // 60}:{s % 60:02d}")
        self._barra.setValue(min(1000, int(self._gravador.nivel * 6000)))

    def _em_segundo_plano(self, acao):
        def rodar():
            try:
                self._sinal.emit(*acao())
            except voz.ErroVoz as erro:
                self._sinal.emit("aviso", str(erro))
            except Exception as erro:
                self._sinal.emit("aviso", f"A voz falhou: {erro}")

        threading.Thread(target=rodar, daemon=True).start()

    def _transcrever(self):
        amostras = self._soltar_microfone()
        self._mostrar("transcrevendo", "Transcrevendo…")
        self._em_segundo_plano(lambda: ("texto", voz.transcrever(amostras)))

    def _baixar(self):
        self._cancelar_download.clear()
        self._mostrar("baixando", "Baixando…")
        ultimo = [-1]

        def progresso(parte):
            if int(parte * 100) != ultimo[0]:
                ultimo[0] = int(parte * 100)
                self._sinal.emit("progresso", parte)

        self._em_segundo_plano(lambda: ("baixado", voz.baixar(progresso, self._cancelar_download)))

    def _ao_sinal(self, tipo, valor):
        if tipo == "progresso":
            self._barra.setValue(int(valor * 1000))
            if not self._cancelar_download.is_set():
                self._texto.setText(f"Baixando… {int(valor * 100)}%")
        elif tipo == "baixado":
            self._mostrar("aviso", "Pronto. Clique no microfone e diga o que você quer.") if valor else self._mostrar("")
        elif tipo == "texto":
            self._mostrar("")
            atual = self._entrada.toPlainText().rstrip()
            self._entrada.setPlainText(f"{atual} {valor}" if atual else valor)
            self._entrada.moveCursor(QtGui.QTextCursor.End)
            self._entrada.setFocus()
        else:
            self._mostrar("aviso", valor)
