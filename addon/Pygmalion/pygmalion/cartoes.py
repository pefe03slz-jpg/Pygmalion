"""Peças da conversa: textos, etapas e os cartões que esperam uma resposta."""
from PySide import QtCore, QtWidgets

Qt = QtCore.Qt


def rotulo(texto="", nome=None, markdown=False):
    r = QtWidgets.QLabel(texto)
    r.setWordWrap(True)
    r.setIndent(0)
    r.setTextFormat(Qt.MarkdownText if markdown else Qt.PlainText)
    r.setTextInteractionFlags(Qt.TextSelectableByMouse)
    politica = r.sizePolicy()  # preserva a altura calculada pela largura
    politica.setHorizontalPolicy(QtWidgets.QSizePolicy.Ignored)
    r.setSizePolicy(politica)
    if nome:
        r.setObjectName(nome)
    return r


def _botao(texto, acao, nome="topo", dica=""):
    b = QtWidgets.QPushButton(texto, objectName=nome)
    b.setToolTip(dica)
    b.clicked.connect(lambda _=False: acao())
    return b


class Etapa(QtWidgets.QFrame):
    MARCAS = {"rodando": ("●", "#d99a2b"), "ok": ("✓", "#3fa35b"), "erro": ("↺", "#d9604f"),
              "desfeita": ("↺", "#8a8a8a")}

    def __init__(self, titulo):
        super().__init__(objectName="etapa")
        self._marca = QtWidgets.QLabel()
        self._marca.setFixedWidth(16)
        self._detalhe = rotulo(nome="ajuda")
        self._detalhe.hide()
        self._botoes = QtWidgets.QWidget()
        self._linha_botoes = QtWidgets.QHBoxLayout(self._botoes)
        self._linha_botoes.setContentsMargins(0, 4, 0, 0)
        self._botoes.hide()
        self._extra = None
        textos = QtWidgets.QVBoxLayout()
        textos.setSpacing(2)
        textos.addWidget(rotulo(titulo))
        textos.addWidget(self._detalhe)
        textos.addWidget(self._botoes)
        self._linha = QtWidgets.QHBoxLayout(self)
        self._linha.setContentsMargins(10, 7, 10, 7)
        self._linha.addWidget(self._marca, 0, Qt.AlignTop)
        self._linha.addLayout(textos, 1)
        self.situacao("rodando")

    def situacao(self, qual, detalhe=""):
        marca, cor = self.MARCAS[qual]
        self._marca.setText(marca)
        self._marca.setStyleSheet(f"color: {cor}; font-weight: bold;")
        if qual == "erro":
            detalhe = f"Não foi feita. {detalhe}"
        self._botoes.hide()
        self._detalhe.setText(detalhe)
        self._detalhe.setVisible(bool(detalhe))

    def perguntar(self, detalhe, responder):
        """Mostra os botões de confirmação. responder recebe "fazer", "nao" ou "todas"."""
        self._detalhe.setText(detalhe)
        self._detalhe.setVisible(bool(detalhe))
        for texto, valor, nome, dica in (
                ("Fazer", "fazer", "principal", "Faz só esta etapa"),
                ("Não fazer", "nao", "topo", "Pula esta etapa e avisa a IA"),
                ("Fazer todas", "todas", "topo", "Não pergunta mais neste pedido")):
            self._linha_botoes.addWidget(_botao(texto, lambda v=valor: responder(v), nome, dica))
        self._linha_botoes.addStretch(1)
        self._botoes.show()

    def oferecer(self, texto, acao, dica=""):
        """Põe ou tira (acao=None) o botão ao lado da etapa."""
        if self._extra is None and acao:
            self._extra = _botao(texto, acao, dica=dica)
            self._linha.addWidget(self._extra, 0, Qt.AlignTop)
        if self._extra is not None:
            self._extra.setVisible(bool(acao))


class _Cartao(QtWidgets.QFrame):
    def __init__(self, titulo):
        super().__init__(objectName="cartao")
        self.coluna = QtWidgets.QVBoxLayout(self)
        self.coluna.setContentsMargins(12, 10, 12, 10)
        self.coluna.setSpacing(6)
        self.coluna.addWidget(rotulo(titulo, "titulo"))
        self._acoes = QtWidgets.QWidget()
        self._final = rotulo(nome="ajuda")
        self._final.hide()

    def _fechar_coluna(self, *botoes):
        linha = QtWidgets.QHBoxLayout(self._acoes)
        linha.setContentsMargins(0, 4, 0, 0)
        for b in botoes:
            linha.addWidget(b)
        linha.addStretch(1)
        self.coluna.addWidget(self._acoes)
        self.coluna.addWidget(self._final)

    def encerrar(self, texto):
        self._acoes.hide()
        self._final.setText(texto)
        self._final.show()


class Plano(_Cartao):
    """Plano com medidas e etapas; nada é montado antes do clique em Montar."""

    def __init__(self, dados, por_etapa, aprovar, mudar):
        super().__init__(f"Plano: {dados['nome']}")
        if dados["resumo"]:
            self.coluna.addWidget(rotulo(dados["resumo"]))
        if dados["medidas"]:
            self.coluna.addWidget(rotulo("Medidas", "secao"))
            for m in dados["medidas"]:
                linha = QtWidgets.QHBoxLayout()
                linha.addWidget(rotulo(m["nome"]), 3)
                valor = m["valor"] + ("\nescolhida pela IA" if m["origem"] == "escolhida" else "")
                linha.addWidget(rotulo(valor, "escolhida" if m["origem"] == "escolhida" else None), 2, Qt.AlignTop)
                self.coluna.addLayout(linha)
        self.coluna.addWidget(rotulo("Etapas", "secao"))
        self.coluna.addWidget(rotulo("\n".join(f"{i}. {e}" for i, e in enumerate(dados["etapas"], 1))))
        self._por_etapa = QtWidgets.QCheckBox("Confirmar cada etapa")
        self._por_etapa.setToolTip("Pergunta antes de cada mudança na peça")
        self._por_etapa.setChecked(por_etapa)
        self.coluna.addWidget(self._por_etapa)
        self._fechar_coluna(
            _botao("Montar", lambda: aprovar(self._por_etapa.isChecked()), "principal"),
            _botao("Mudar o plano", mudar))

    def por_etapa(self):
        return self._por_etapa.isChecked()

    def encerrar(self, texto):
        super().encerrar(texto)
        self._por_etapa.hide()


class Perguntas(_Cartao):
    """Medidas que a IA não deve adivinhar. Campo vazio aceita a sugestão."""

    def __init__(self, perguntas, responder):
        super().__init__("Faltam medidas importantes")
        self._campos = []
        for p in perguntas:
            self.coluna.addWidget(rotulo(p["pergunta"]))
            campo = QtWidgets.QLineEdit()
            campo.setAccessibleName(p["pergunta"])
            campo.setPlaceholderText(f"Sugestão: {p['sugestao']}" if p["sugestao"] else "")
            campo.returnPressed.connect(lambda: responder(self.respostas()))
            self.coluna.addWidget(campo)
            self._campos.append((p, campo))
        if any(p["sugestao"] for p in perguntas):
            self.coluna.addWidget(rotulo("Deixe em branco para usar a sugestão.", "ajuda"))
        self._fechar_coluna(_botao("Responder", lambda: responder(self.respostas()), "principal"))

    def respostas(self):
        """Lista de (pergunta, resposta), ou None com o cursor no campo que falta."""
        pares = []
        for p, campo in self._campos:
            texto = campo.text().strip() or p["sugestao"]
            if not texto:
                campo.setFocus()
                return None
            pares.append((p["pergunta"], texto))
        return pares

    def encerrar(self, texto):
        super().encerrar(texto)
        for _, campo in self._campos:
            campo.setEnabled(False)


def pagina_privacidade(aceitar):
    pagina = QtWidgets.QWidget()
    coluna = QtWidgets.QVBoxLayout(pagina)
    coluna.setContentsMargins(14, 14, 14, 14)
    coluna.setSpacing(8)
    coluna.addWidget(rotulo("Antes de começar", "titulo"))
    coluna.addWidget(rotulo("Para montar a peça, o Pygmalion envia dados pela internet à IA que você escolher."))
    for titulo, texto in (
            ("O que é enviado", "Seus pedidos e a peça que está na tela, mesmo que não tenha sido feita aqui: nome, medidas, "
                               "etapas, posições e uma imagem."),
            ("Para quem", "Antigravity: Google.\nOpenCode: OpenCode e a empresa do modelo escolhido.\n"
                          "Claude e Claude Code: Anthropic."),
            ("O que o Pygmalion não envia", "Sua voz: ela vira texto aqui no computador. Nem os documentos "
                                            "que não estão na tela. "
                                            "As chaves só vão para o serviço de cada uma."),
            ("Atenção", "O Antigravity e o Claude Code têm ferramentas próprias e podem ler arquivos do "
                        "computador. Em projeto sigiloso, confira antes as regras de uso da IA.")):
        coluna.addWidget(rotulo(titulo, "secao"))
        coluna.addWidget(rotulo(texto))
    coluna.addStretch(1)
    linha = QtWidgets.QHBoxLayout()
    linha.addStretch(1)
    linha.addWidget(_botao("Entendi, continuar", aceitar, "principal"))
    coluna.addLayout(linha)
    rolagem = QtWidgets.QScrollArea()
    rolagem.setWidgetResizable(True)
    rolagem.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    pagina.setObjectName("conversa")
    rolagem.setWidget(pagina)
    return rolagem
