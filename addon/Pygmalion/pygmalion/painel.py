"""Painel de chat encaixado na janela do FreeCAD."""
import re
import threading

from PySide import QtCore, QtGui, QtWidgets

from . import agy, claude_code, conectar, config
from .cartoes import Etapa, Perguntas, Plano, pagina_privacidade
from .cartoes import rotulo as _rotulo
from .ditado import Ditado
from .esquemas import NOMES_CONVERSA, descrever, detalhar
from .ferramentas import SEM_TRANSACAO, ErroFerramenta, Oficina, pasta_exportacao
from .motor import conduzir
from .ponte import Ponte
from .provedores import criar_provedor as provedor_do_modelo
from .provedores.base import ErroProvedor
from .provedores.modelos import MODELO_PADRAO, MODELOS
from .terminal import NIVEIS, ErroTerminal

Qt = QtCore.Qt

# Tons translúcidos: funcionam nos temas claro e escuro sem brigar com eles.
ESTILO = """
#Pygmalion QLabel { background: transparent; }
#Pygmalion QScrollArea, #Pygmalion #conversa { background: transparent; border: none; }
#Pygmalion #usuario { background: rgba(70, 130, 220, 60); border-radius: 8px; padding: 8px 10px; }
#Pygmalion #etapa { background: rgba(128, 128, 128, 34); border-radius: 6px; }
#Pygmalion #aviso { background: rgba(214, 120, 40, 48); border-radius: 6px; padding: 8px 10px; }
#Pygmalion #titulo { font-size: 15px; font-weight: 600; }
#Pygmalion #secao { font-weight: 600; margin-top: 4px; }
#Pygmalion #escolhida { color: #d99a2b; }
#Pygmalion #cartao { background: rgba(70, 130, 220, 28); border: 1px solid rgba(70, 130, 220, 140);
    border-radius: 8px; }
#Pygmalion #ajuda { color: rgba(128, 128, 128, 255); }
#Pygmalion #caixa { border: 1px solid rgba(128, 128, 128, 120); border-radius: 8px; }
#Pygmalion #caixa QPlainTextEdit { border: none; background: transparent; }
#Pygmalion QPushButton#principal { background: #2f6fd0; color: white; border: none; border-radius: 6px;
    padding: 6px 16px; font-weight: 600; }
#Pygmalion QPushButton#principal:hover { background: #3b7de0; }
#Pygmalion QPushButton#principal:disabled { background: rgba(128, 128, 128, 90); }
#Pygmalion QPushButton#parar { background: transparent; border: 1px solid #d9604f; border-radius: 6px;
    padding: 5px 16px; font-weight: 600; }
#Pygmalion QPushButton#parar:hover { background: rgba(217, 96, 79, 50); }
#Pygmalion QPushButton#topo { min-width: 0; padding: 4px 10px; }
#Pygmalion #modos { background: rgba(0, 0, 0, 60); border-radius: 8px; }
#Pygmalion QPushButton#modo { background: transparent; border: none; border-radius: 6px; padding: 5px 4px;
    min-width: 0; }
#Pygmalion QPushButton#modo:hover { background: rgba(128, 128, 128, 50); }
#Pygmalion QPushButton#modo:checked { background: #2f6fd0; color: white; font-weight: 600; }
#Pygmalion QPushButton#modo:disabled:!checked { color: rgba(128, 128, 128, 150); }
#Pygmalion QPushButton#provedor { border: 1px solid rgba(128, 128, 128, 120); border-radius: 8px;
    background: transparent; }
#Pygmalion QPushButton#provedor:hover { background: rgba(70, 130, 220, 40); }
#Pygmalion QPushButton#provedor:checked { background: rgba(70, 130, 220, 60); border-color: #4682dc; }
#Pygmalion QPushButton#exemplo { text-align: left; padding: 8px 10px; border-radius: 6px;
    border: 1px solid rgba(128, 128, 128, 110); background: transparent; }
#Pygmalion QPushButton#exemplo:hover { background: rgba(70, 130, 220, 40); }
"""

EXEMPLOS = (
    "Chapa de 80 x 50 x 10 mm com furo de 12 mm no centro",
    "Suporte em L de 60 x 40 mm, 5 mm de espessura e 30 mm de largura",
    "Flange de 100 mm de diâmetro com furo central e 4 furos em volta",
)


APROVA = re.compile(r"(ok|sim|aprov(o|ado|a)|pode( (montar|fazer|ir|come[cç]ar))?|monta(r)?|beleza)[\s.!]*", re.I)
MUDAM_FORMA = {"nova_peca", "criar_esboco", "extrudar", "furar", "repetir", "acabar_bordas", "posicionar", "remover", "unir_corpos"}
AVISO_ATUAL = "lido-2"  # muda quando o que é enviado muda, para avisar de novo
EDICAO_ABERTA = "Há uma edição aberta no painel Tarefas. Clique em OK ou Cancel lá e tente de novo."
IAS = {"claude": claude_code, "antigravity": agy}  # provedores do modo MCP, com a conta do usuário
PAUSA = 0.6  # segundos entre etapas, para ver a peça mudar
ESPERA_FORA_MS = 150_000  # menos que a espera do servidor MCP


class _Entrada(QtWidgets.QPlainTextEdit):
    enviar = QtCore.Signal()

    def keyPressEvent(self, evento):
        if evento.key() in (Qt.Key_Return, Qt.Key_Enter) and not evento.modifiers() & Qt.ShiftModifier:
            self.enviar.emit()
        else:
            super().keyPressEvent(evento)


class Painel(QtWidgets.QWidget):
    _aviso = QtCore.Signal(str, dict)
    _tarefa = QtCore.Signal(object)
    _fim = QtCore.Signal(str, str)
    _mcp = QtCore.Signal(str, dict)
    _terminal = QtCore.Signal(str, dict)

    def __init__(self, criar_provedor=provedor_do_modelo):
        super().__init__(objectName="Pygmalion")
        self._criar_provedor = criar_provedor
        self._oficina = Oficina()
        self._provedor = None
        self._parar = threading.Event()
        self._ocupado = False
        self._etapas = {}
        self._resposta = None
        self._gasto_pedido = self._gasto_total = 0.0
        self._ponte = None
        self._vez = threading.Lock()  # uma ferramenta de cada vez no modo MCP
        self._pausado = threading.Event()
        self._visto = QtCore.QElapsedTimer()
        self._cliente = ""
        self._modo = None
        self._ia = "antigravity"  # provedor em uso no modo MCP
        self._conversa_mcp = agy.Conversa()
        self._pedindo = False  # pedido feito neste painel, em andamento no programa da IA
        self._resposta_mcp = None
        self._pensando_mcp = None
        self._modelos_mcp = {}  # modelos já buscados, por IA
        self._ligado = False
        self._privacidade_lida = config.ler().get(config.PRIVACIDADE) == AVISO_ATUAL
        self._cartao = None  # plano ou perguntas à espera de resposta
        self._origem_cartao = ""  # "api", "mcp" ou "fora", para outro aplicativo
        self._na_fila = ""  # resposta de cartão dada antes de a IA terminar de falar
        self._plano_aprovado = self._peca_do_plano = False
        self._interrompido = False  # o último pedido parou no meio e pode continuar
        self._por_etapa = config.ler().get(config.POR_ETAPA) == "sim"
        self._sem_confirmar = False  # "Fazer todas" vale até o próximo pedido
        self._etapa_atual = None
        self._esperando = None  # tarefa que aguarda a confirmação da etapa
        self._conferencia = None  # última conferência, que oferece exportar
        self._feitas = []  # [(cartão, nome da transação)] que ainda dá para desfazer

        self.setStyleSheet(ESTILO)
        self.setMinimumWidth(300)
        self._paginas = QtWidgets.QStackedLayout(self)
        self._paginas.addWidget(self._pagina_chat())
        self._paginas.addWidget(self._pagina_config())
        self._paginas.addWidget(pagina_privacidade(self._ao_ler_privacidade))
        self._aviso.connect(self._ao_avisar)
        self._tarefa.connect(self._ao_executar)
        self._fim.connect(self._ao_terminar)
        self._mcp.connect(self._ao_mcp)
        self._terminal.connect(self._ao_terminal)
        self._relogio = QtCore.QTimer(self)
        self._relogio.timeout.connect(self._mostrar_conexao)
        relogio_peca = QtCore.QTimer(self)
        relogio_peca.timeout.connect(self._mostrar_peca)
        relogio_peca.start(1000)
        self.nova_conversa()
        modo = config.ler().get(config.MODO)
        self.trocar_modo(modo if modo in self._modos else "api", gravar=False)
        salvo = config.ler().get(config.PROVEDOR_MCP)
        if modo == "mcp" and salvo in IAS:  # ao reabrir, volta direto para a conversa
            self._usar_ia(salvo)
            self._areas.setCurrentIndex(1)

    # --- telas --------------------------------------------------------------

    def _pagina_chat(self):
        pagina = QtWidgets.QWidget()
        coluna = QtWidgets.QVBoxLayout(pagina)
        coluna.setContentsMargins(10, 8, 10, 10)
        moldura = QtWidgets.QFrame(objectName="modos")
        linha = QtWidgets.QHBoxLayout(moldura)
        linha.setContentsMargins(3, 3, 3, 3)
        linha.setSpacing(3)
        self._modos = {}
        for codigo, texto, dica in (
                ("api", "API", "Usa a sua chave do OpenCode ou do Claude, paga por uso"),
                ("mcp", "MCP", "Usa a sua conta do Claude ou do Antigravity")):
            botao = QtWidgets.QPushButton(texto, objectName="modo")
            botao.setCheckable(True)
            botao.setAutoExclusive(True)
            botao.setToolTip(dica)
            botao.setMinimumHeight(34)
            botao.clicked.connect(lambda _=False, c=codigo: self.trocar_modo(c))
            linha.addWidget(botao, 1)
            self._modos[codigo] = botao
        coluna.addWidget(moldura)
        self._areas = QtWidgets.QStackedWidget()
        self._areas.addWidget(self._area_api())
        self._areas.addWidget(self._area_mcp())
        self._areas.addWidget(self._area_provedores())
        coluna.addWidget(self._areas, 1)
        return pagina

    def _area_api(self):
        pagina = QtWidgets.QWidget()
        coluna = QtWidgets.QVBoxLayout(pagina)
        coluna.setContentsMargins(0, 0, 0, 0)

        self._modelo = QtWidgets.QComboBox()
        self._modelo.setAccessibleName("Modelo de IA")
        for codigo, m in MODELOS.items():
            self._modelo.addItem(m.nome, codigo)
            preco = f"US$ {m.entrada:.2f} entrada / {m.saida:.2f} saída por milhão de tokens".replace(".", ",")
            self._modelo.setItemData(self._modelo.count() - 1, preco, Qt.ToolTipRole)
        atual = self._modelo.findData(config.ler().get(config.MODELO) or MODELO_PADRAO)
        self._modelo.setCurrentIndex(max(atual, 0))
        self._modelo.activated.connect(self._ao_trocar_modelo)
        self._nova = QtWidgets.QPushButton("Nova", objectName="topo")
        self._nova.setToolTip("Começa outra conversa. A peça atual continua aberta.")
        self._nova.clicked.connect(self.nova_conversa)
        self._ajustes = QtWidgets.QPushButton("Ajustes", objectName="topo")
        self._ajustes.setToolTip("Chave da API e limite de gasto")
        self._ajustes.clicked.connect(self.abrir_config)
        topo = QtWidgets.QHBoxLayout()
        topo.addWidget(self._modelo, 1)
        topo.addWidget(self._nova)
        topo.addWidget(self._ajustes)
        coluna.addLayout(topo)

        self._rolagem = QtWidgets.QScrollArea()
        self._rolagem.setWidgetResizable(True)
        self._rolagem.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._rolagem.verticalScrollBar().rangeChanged.connect(
            lambda _, fim: self._rolagem.verticalScrollBar().setValue(fim))
        coluna.addWidget(self._rolagem, 1)

        caixa = QtWidgets.QFrame(objectName="caixa")
        dentro = QtWidgets.QVBoxLayout(caixa)
        dentro.setContentsMargins(6, 4, 6, 6)
        self._entrada = _Entrada()
        self._entrada.setPlaceholderText("Descreva a peça ou a mudança…")
        self._entrada.setAccessibleName("Pedido")
        self._entrada.setFixedHeight(64)
        self._entrada.enviar.connect(self._ao_enviar)
        self._botao = QtWidgets.QPushButton("Enviar", objectName="principal")
        self._botao.clicked.connect(self._ao_botao)
        self._gasto = QtWidgets.QLabel(objectName="ajuda")
        self._gasto.setToolTip("Estimativa pela tabela de preços. O valor cobrado aparece no site do provedor.")
        rodape = QtWidgets.QHBoxLayout()
        self._ditado = Ditado(self._entrada)
        self._rotulos_peca = [_rotulo(nome="ajuda")]
        rodape.addWidget(self._gasto, 1)
        rodape.addWidget(self._ditado.botao)
        rodape.addWidget(self._botao)
        dentro.addWidget(self._rotulos_peca[0])
        dentro.addWidget(self._entrada)
        dentro.addWidget(self._ditado)
        dentro.addLayout(rodape)
        coluna.addWidget(caixa)
        return pagina

    def _area_provedores(self):
        pagina = QtWidgets.QWidget()
        coluna = QtWidgets.QVBoxLayout(pagina)
        coluna.setContentsMargins(0, 6, 0, 0)
        coluna.setSpacing(8)
        coluna.addWidget(_rotulo("Escolha o provedor", "titulo"))
        coluna.addWidget(_rotulo("Usa a sua conta, sem chave de API.", "ajuda"))
        self._provedores = {}  # {ia: (botão, situação, como instalar)}
        for ia, programa in IAS.items():
            # Botões não formatam texto; os rótulos vão por cima.
            botao = QtWidgets.QPushButton(objectName="provedor")
            botao.setCheckable(True)
            botao.setAutoExclusive(True)
            botao.setMinimumHeight(84)
            situacao = _rotulo()
            dentro = QtWidgets.QVBoxLayout(botao)
            dentro.setContentsMargins(12, 8, 12, 8)
            dentro.setSpacing(2)
            for item in (_rotulo(programa.NOME, "secao"), _rotulo(f"Pelo {programa.PROGRAMA}", "ajuda"), situacao):
                item.setAttribute(Qt.WA_TransparentForMouseEvents)
                dentro.addWidget(item)
            botao.clicked.connect(lambda _=False, i=ia: self.escolher_provedor(i))
            falta = _rotulo(f"Instale o [{programa.PROGRAMA}]({programa.SITE}), entre na sua conta e reabra o FreeCAD.",
                            markdown=True)
            falta.setTextInteractionFlags(Qt.TextBrowserInteraction)
            falta.setOpenExternalLinks(True)
            coluna.addWidget(botao)
            coluna.addWidget(falta)
            self._provedores[ia] = botao, situacao, falta
        coluna.addStretch(1)
        return pagina

    def _mostrar_provedores(self):
        salvo = config.ler().get(config.PROVEDOR_MCP)
        for ia, (botao, situacao, falta) in self._provedores.items():
            instalado, ligado = IAS[ia].comando() is not None, self._esta_ligado(ia)
            if not instalado and not ligado:
                cor, texto = "#8a8a8a", "Não instalado"
            elif not ligado:
                cor, texto = "#d99a2b", "Falta conectar (um clique)"
            else:
                cor, texto = "#3fa35b", "Instalado" if ia == "claude" else "Conectado"
            situacao.setText(f"● {texto}")
            situacao.setStyleSheet(f"color: {cor};")
            botao.setAccessibleName(f"{IAS[ia].NOME}: {texto}")
            botao.setEnabled(instalado or ligado)
            botao.setChecked(ia == salvo)
            falta.setVisible(not instalado)
        self._areas.setCurrentIndex(2)

    def _area_mcp(self):
        pagina = QtWidgets.QWidget()
        coluna = QtWidgets.QVBoxLayout(pagina)
        coluna.setContentsMargins(0, 0, 0, 0)

        self._nome_ia = _rotulo(nome="secao")
        self._trocar_ia = QtWidgets.QPushButton("Trocar", objectName="topo")
        self._trocar_ia.setToolTip("Trocar de provedor")
        self._trocar_ia.clicked.connect(lambda: self.trocar_modo("mcp"))
        linha = QtWidgets.QHBoxLayout()
        linha.addWidget(self._nome_ia, 1)
        linha.addWidget(self._trocar_ia)
        coluna.addLayout(linha)
        self._nova_mcp = QtWidgets.QPushButton("Nova", objectName="topo")
        self._nova_mcp.setToolTip("Começa outra conversa. A peça atual continua aberta.")
        self._nova_mcp.clicked.connect(self.nova_conversa_mcp)
        linha.addWidget(self._nova_mcp)

        self._modelo_mcp, self._nivel_mcp = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self._modelo_mcp.activated.connect(self._ao_trocar_modelo_mcp)
        self._nivel_mcp.activated.connect(self._ao_trocar_nivel_mcp)
        self._escolhas_mcp = QtWidgets.QWidget()
        grade = QtWidgets.QGridLayout(self._escolhas_mcp)
        grade.setContentsMargins(0, 0, 0, 0)
        grade.setColumnStretch(1, 1)
        for i, (texto, lista) in enumerate((("Modelo", self._modelo_mcp), ("Raciocínio", self._nivel_mcp))):
            grade.addWidget(QtWidgets.QLabel(texto, objectName="ajuda"), i, 0)
            grade.addWidget(lista, i, 1)
        coluna.addWidget(self._escolhas_mcp)

        cartao = QtWidgets.QFrame(objectName="etapa")
        dentro = QtWidgets.QHBoxLayout(cartao)
        dentro.setContentsMargins(10, 8, 10, 8)
        self._luz = QtWidgets.QLabel("●")
        self._luz.setFixedWidth(16)
        self._conexao = _rotulo()
        self._pausa = QtWidgets.QPushButton("Pausar", objectName="topo")
        self._pausa.setToolTip("Segura os pedidos que vêm de fora do painel")
        self._pausa.clicked.connect(self._ao_pausar)
        dentro.addWidget(self._luz)
        dentro.addWidget(self._conexao, 1)
        dentro.addWidget(self._pausa)
        coluna.addWidget(cartao)

        self._guia = QtWidgets.QWidget()
        passos = QtWidgets.QVBoxLayout(self._guia)
        passos.setContentsMargins(0, 4, 0, 4)
        passos.addWidget(_rotulo("Clique em Conectar para o Antigravity enxergar o Pygmalion. Só precisa uma vez."))
        self._ligar = QtWidgets.QPushButton("Conectar", objectName="principal")
        self._ligar.setToolTip("Acrescenta o Pygmalion à configuração de MCP do Antigravity")
        self._ligar.clicked.connect(lambda: self._conectar(conectar.conectar_antigravity))
        botoes = QtWidgets.QHBoxLayout()
        botoes.addWidget(self._ligar)
        botoes.addStretch(1)
        passos.addLayout(botoes)
        coluna.addWidget(self._guia)

        self._sem_programa = _rotulo(nome="aviso", markdown=True)
        self._sem_programa.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self._sem_programa.setOpenExternalLinks(True)
        coluna.addWidget(self._sem_programa)
        self._aviso_mcp = _rotulo(nome="aviso")
        self._aviso_mcp.hide()
        coluna.addWidget(self._aviso_mcp)

        self._rolagem_mcp = QtWidgets.QScrollArea()
        self._rolagem_mcp.setWidgetResizable(True)
        self._rolagem_mcp.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        barra = self._rolagem_mcp.verticalScrollBar()
        barra.rangeChanged.connect(lambda _, fim: barra.setValue(fim))
        coluna.addWidget(self._rolagem_mcp, 1)
        self._limpar_lista_mcp()

        self._caixa_mcp = QtWidgets.QFrame(objectName="caixa")
        dentro = QtWidgets.QVBoxLayout(self._caixa_mcp)
        dentro.setContentsMargins(6, 4, 6, 6)
        self._entrada_mcp = _Entrada()
        self._entrada_mcp.setPlaceholderText("Descreva a peça ou a mudança…")
        self._entrada_mcp.setFixedHeight(64)
        self._entrada_mcp.enviar.connect(self._pedir_mcp)
        self._botao_mcp = QtWidgets.QPushButton("Enviar", objectName="principal")
        self._botao_mcp.clicked.connect(self._ao_botao_mcp)
        rodape = QtWidgets.QHBoxLayout()
        self._ditado_mcp = Ditado(self._entrada_mcp)
        self._rotulos_peca.append(_rotulo(nome="ajuda"))
        self._conta_mcp = _rotulo(nome="ajuda")
        rodape.addWidget(self._conta_mcp, 1)
        rodape.addWidget(self._ditado_mcp.botao)
        rodape.addWidget(self._botao_mcp)
        dentro.addWidget(self._rotulos_peca[1])
        dentro.addWidget(self._entrada_mcp)
        dentro.addWidget(self._ditado_mcp)
        dentro.addLayout(rodape)
        coluna.addWidget(self._caixa_mcp)
        return pagina

    def _limpar_lista_mcp(self):
        corpo = QtWidgets.QWidget(objectName="conversa")
        self._lista_mcp = QtWidgets.QVBoxLayout(corpo)
        self._lista_mcp.setContentsMargins(0, 6, 6, 6)
        self._lista_mcp.setSpacing(8)
        self._lista_mcp.addStretch(1)
        self._rolagem_mcp.setWidget(corpo)

    def _pagina_config(self):
        pagina = QtWidgets.QWidget()
        coluna = QtWidgets.QVBoxLayout(pagina)
        coluna.setContentsMargins(14, 14, 14, 14)
        coluna.setSpacing(8)
        coluna.addWidget(_rotulo("Ajustes", "titulo"))
        coluna.addSpacing(6)
        coluna.addWidget(_rotulo("Basta a chave da IA que você vai usar.", "ajuda"))
        self._campos = {}
        for provedor, nome, link in (
                ("opencode", "OpenCode", "[Criar no OpenCode](https://opencode.ai)"),
                ("claude", "Claude", "[Criar no Console da Anthropic](https://platform.claude.com)")):
            coluna.addWidget(_rotulo(f"Chave da API do {nome}"))
            campo = QtWidgets.QLineEdit()
            campo.setEchoMode(QtWidgets.QLineEdit.Password)
            campo.setAccessibleName(f"Chave da API do {nome}")
            campo.returnPressed.connect(self._salvar_config)
            coluna.addWidget(campo)
            rotulo = _rotulo(link, markdown=True)
            rotulo.setTextInteractionFlags(Qt.TextBrowserInteraction)
            rotulo.setOpenExternalLinks(True)
            coluna.addWidget(rotulo)
            coluna.addSpacing(10)
            self._campos[provedor] = campo
        coluna.addWidget(_rotulo("Limite de gasto por pedido"))
        self._limite = QtWidgets.QDoubleSpinBox()
        self._limite.setPrefix("US$ ")
        self._limite.setRange(0.05, 50)
        self._limite.setSingleStep(0.10)
        self._limite.setAccessibleName("Limite de gasto por pedido")
        coluna.addWidget(self._limite)
        coluna.addWidget(_rotulo("Ao chegar no limite, a IA para e a peça fica como está.", "ajuda"))
        coluna.addSpacing(10)
        coluna.addWidget(_rotulo(
            "Tudo fica no arquivo .env, só neste computador. Ele não vai para o GitHub.", "ajuda"))
        self._erro_config = _rotulo(nome="aviso")
        self._erro_config.hide()
        coluna.addWidget(self._erro_config)
        coluna.addStretch(1)
        self._voltar = QtWidgets.QPushButton("Voltar")
        self._voltar.clicked.connect(self._voltar_ao_chat)
        privacidade = QtWidgets.QPushButton("Privacidade", objectName="topo")
        privacidade.setToolTip("O que é enviado à IA e para quem")
        privacidade.clicked.connect(lambda: self._paginas.setCurrentIndex(2))
        salvar = QtWidgets.QPushButton("Salvar", objectName="principal")
        salvar.clicked.connect(self._salvar_config)
        botoes = QtWidgets.QHBoxLayout()
        botoes.addWidget(self._voltar)
        botoes.addWidget(privacidade)
        botoes.addStretch(1)
        botoes.addWidget(salvar)
        coluna.addLayout(botoes)
        return pagina

    def abrir_config(self):
        if self._ocupado or self._pedindo:
            return
        salvas = config.ler()
        for provedor, campo in self._campos.items():
            campo.clear()
            tem = salvas.get(config.CHAVES[provedor])
            campo.setPlaceholderText("Chave já salva. Digite para trocar." if tem else "Cole a chave aqui")
        self._limite.setValue(config.limite_usd())
        self._erro_config.hide()
        self._paginas.setCurrentIndex(1)

    def _salvar_config(self):
        digitadas = {n: c.text().strip() for n, c in self._campos.items() if c.text().strip()}
        salvas = config.ler()
        tem = {n for n, variavel in config.CHAVES.items() if salvas.get(variavel)} | set(digitadas)
        if not tem:
            return self._mostrar_erro_config("Digite ao menos uma chave para continuar.")
        novos = {config.LIMITE: f"{self._limite.value():.2f}"}
        novos.update({config.CHAVES[n]: chave for n, chave in digitadas.items()})
        modelo = self._modelo.currentData()
        if MODELOS[modelo].provedor not in tem:  # escolhe um modelo que a chave atende
            modelo = next(c for c, m in MODELOS.items() if m.provedor in tem)
            novos[config.MODELO] = modelo
        try:
            config.gravar(novos)
        except (OSError, ValueError) as erro:
            return self._mostrar_erro_config(f"Não consegui salvar: {erro}")
        self._modelo.setCurrentIndex(self._modelo.findData(modelo))
        for campo in self._campos.values():
            campo.clear()
        if digitadas:
            self.nova_conversa()  # a conversa antiga pertence à chave anterior
        self._mostrar_gasto()
        self._voltar_ao_chat()

    def _mostrar_erro_config(self, texto):
        self._erro_config.setText(texto)
        self._erro_config.show()

    # --- privacidade ----------------------------------------------------------

    def _voltar_ao_chat(self):
        self._paginas.setCurrentIndex(0 if self._privacidade_lida else 2)

    def _ao_ler_privacidade(self):
        self._privacidade_lida = True
        try:
            config.gravar({config.PRIVACIDADE: AVISO_ATUAL})
        except OSError:
            pass  # vale para esta sessão
        self._voltar_ao_chat()

    # --- modos --------------------------------------------------------------

    def trocar_modo(self, modo, gravar=True):
        """A peça continua a mesma; muda só quem comanda."""
        self._voltar_ao_chat()
        if self._ocupado or self._pedindo:
            return
        self._modos[modo].setChecked(True)
        if modo != self._modo:  # a outra IA não conhece este plano
            self._encerrar_cartao("Cancelado pela troca de modo.")
            self._plano_aprovado = False
        self._modo = modo
        if modo == "api":
            self._areas.setCurrentIndex(0)
        else:
            self._usar_ia(self._ia)
            self._mostrar_provedores()
        if modo == "mcp" and self._ponte is None:
            try:
                self._ponte = Ponte(self._atender_mcp)
                self._aviso_mcp.hide()
            except OSError as erro:
                self._avisar_mcp(f"Não consegui abrir a conexão local: {erro}")
            self._relogio.start(1000)
            self._mostrar_conexao()
        elif modo == "api" and self._ponte is not None:
            self.desligar()
        if gravar:
            try:
                config.gravar({config.MODO: modo})
            except OSError:
                pass

    def escolher_provedor(self, ia):
        if self._ocupado or self._pedindo:
            return
        self._usar_ia(ia)
        self._areas.setCurrentIndex(1)
        try:
            config.gravar({config.PROVEDOR_MCP: ia})
        except OSError:
            pass
        if not self._ligado and IAS[ia].comando() is not None:
            self._conectar(conectar.conectar_antigravity)
        self._entrada_mcp.setFocus()

    def _usar_ia(self, ia):
        """Prepara a conversa do modo MCP para o provedor."""
        if ia != self._ia:
            self._encerrar_cartao("Cancelado pela troca de provedor.")
            self._plano_aprovado = False
            self._ia = ia
            self._conversa_mcp = IAS[ia].Conversa()
            self._resposta_mcp = None
            self._aviso_mcp.hide()
            if self._lista_mcp.count() > 1:
                self._adicionar_mcp(_rotulo("Outra IA assumiu. Ela vê a peça, mas não a conversa anterior.", "aviso"))
        nome = IAS[ia].NOME
        self._nome_ia.setText(nome)
        self._modelo_mcp.setAccessibleName(f"Modelo do {nome}")
        self._nivel_mcp.setAccessibleName(f"Nível de raciocínio do {nome}")
        self._entrada_mcp.setAccessibleName(f"Pedido ao {nome}")
        self._conta_mcp.setText(f"Usa sua conta do {nome}")
        self._sem_programa.setText(IAS[ia].FALTA)
        self._ligado = self._esta_ligado(self._ia)
        self._mostrar_modelos()
        self._buscar_modelos()
        self._mostrar_conexao()

    @staticmethod
    def _esta_ligado(ia):
        """O Claude recebe a conexão a cada pedido; só o Antigravity precisa do botão Conectar."""
        return conectar.antigravity_conectado() if ia == "antigravity" else IAS[ia].comando() is not None

    def usar_claude_code(self):
        """Deixa pedir a peça de dentro do Claude Code, em vez de pelo painel."""
        if self._ocupado or self._pedindo:
            return
        self.trocar_modo("mcp")
        self.escolher_provedor("claude")
        self._conectar(conectar.conectar_claude)

    def _travar_modos(self, travar):
        for modo, botao in self._modos.items():
            botao.setEnabled(not travar or modo == self._modo)
        self._trocar_ia.setEnabled(not travar)

    def desligar(self):
        self._relogio.stop()
        self._recusar_espera("O usuário fechou o painel.")
        for ditado in (self._ditado, self._ditado_mcp):
            if ditado.estado == "ouvindo":
                ditado.cancelar()
        if self._pedindo:
            self._conversa_mcp.parar()
        if self._ponte is not None:
            self._ponte.fechar()
            self._ponte = None
        self._visto.invalidate()

    def _conectar(self, acao):
        self._ligar.setEnabled(False)

        def rodar():
            try:
                self._mcp.emit("aviso", {"texto": acao()})
            except Exception as erro:
                self._mcp.emit("aviso", {"texto": str(erro)})

        threading.Thread(target=rodar, daemon=True).start()

    def _avisar_mcp(self, texto):
        self._aviso_mcp.setText(texto)
        self._aviso_mcp.show()

    def _mostrar_conexao(self):
        instalado = IAS[self._ia].comando() is not None
        de_fora = self._visto.isValid() and self._visto.elapsed() < 9000 and not self._pedindo
        if self._pausado.is_set():
            cor, texto = "#d9604f", "Pausado. Nenhum pedido mexe na peça."
        elif self._pedindo or self._ocupado:
            cor, texto = "#d99a2b", "Trabalhando na peça"
        elif self._ligado:
            cor, texto = "#3fa35b", "Pronto para receber pedidos"
        elif de_fora:
            cor, texto = "#3fa35b", f"Conectado: {self._cliente or 'outro programa'}. Faça os pedidos por lá."
        else:
            cor, texto = "#8a8a8a", "Não conectado"
        self._luz.setStyleSheet(f"color: {cor};")
        self._conexao.setText(texto)
        do_claude = self._ia == "claude"
        self._guia.setVisible(not do_claude and not self._ligado and not de_fora)
        self._sem_programa.setVisible(not instalado and (do_claude or self._ligado))
        pode_pedir = self._ligado and instalado
        for item in (self._caixa_mcp, self._escolhas_mcp, self._nova_mcp):
            item.setVisible(pode_pedir)
        self._pausa.setVisible(de_fora or self._pausado.is_set())
        self._botao_mcp.setEnabled(not self._pausado.is_set())

    def _ao_pausar(self):
        parar = not self._pausado.is_set()
        self._pausado.set() if parar else self._pausado.clear()
        if parar:
            self._recusar_espera("O usuário pausou o trabalho.")
        self._pausa.setText("Continuar" if parar else "Pausar")
        self._mostrar_conexao()

    # --- pedidos por MCP, com a conta do usuário -------------------------------

    def nova_conversa_mcp(self):
        if self._pedindo or self._ocupado:
            return
        self._conversa_mcp = IAS[self._ia].Conversa()
        self._comecar_do_zero()
        self._resposta_mcp = None
        self._limpar_lista_mcp()

    def _adicionar_mcp(self, item):
        fim = self._lista_mcp.count() - 1
        if self._pensando_mcp is not None:
            fim -= 1  # "Pensando…" fica sempre por último
        self._lista_mcp.insertWidget(fim, item)
        return item

    def _buscar_modelos(self):
        ia = self._ia
        if ia in self._modelos_mcp or IAS[ia].comando() is None:
            return
        self._modelos_mcp[ia] = []

        def rodar():
            try:
                self._terminal.emit("modelos", {"ia": ia, "lista": IAS[ia].modelos()})
            except Exception:
                pass  # sem a lista, vale o modelo padrão

        threading.Thread(target=rodar, daemon=True).start()

    def _mostrar_modelos(self):
        self._modelo_mcp.clear()
        for modelo in self._lista_modelos():
            self._modelo_mcp.addItem(modelo.nome, modelo.codigo)
        salvo = config.ler().get(IAS[self._ia].MODELO, "")
        indice = self._modelo_mcp.findData(salvo)
        if indice < 0:  # a primeira versão gravava o nível junto do modelo
            indice = self._modelo_mcp.findData(salvo.rpartition("-")[0])
        self._modelo_mcp.setCurrentIndex(max(indice, 0))
        self._mostrar_niveis()

    def _lista_modelos(self):
        return [IAS[self._ia].PADRAO, *self._modelos_mcp.get(self._ia, [])]

    def _mostrar_niveis(self):
        """Só os níveis que o modelo escolhido aceita."""
        atual = self._modelo_mcp.currentData()
        niveis = next(m.niveis for m in self._lista_modelos() if m.codigo == atual)
        self._nivel_mcp.clear()
        self._nivel_mcp.addItem("Padrão do modelo", "")
        for nivel in niveis:
            self._nivel_mcp.addItem(NIVEIS[nivel], nivel)
        salvo = config.ler().get(IAS[self._ia].NIVEL, "")
        self._nivel_mcp.setCurrentIndex(max(self._nivel_mcp.findData(salvo), 0))
        self._nivel_mcp.setEnabled(bool(niveis) and not self._pedindo)
        self._nivel_mcp.setToolTip(
            "Níveis altos pensam mais, demoram mais e gastam mais do limite da sua conta." if niveis else
            "Esta opção não deixa escolher o nível de raciocínio.")

    def _ao_trocar_modelo_mcp(self):
        self._gravar_escolha(IAS[self._ia].MODELO, self._modelo_mcp)
        self._mostrar_niveis()

    def _ao_trocar_nivel_mcp(self):
        self._gravar_escolha(IAS[self._ia].NIVEL, self._nivel_mcp)

    @staticmethod
    def _gravar_escolha(nome, lista):
        try:
            config.gravar({nome: lista.currentData()})
        except OSError:
            pass  # vale para esta sessão

    def _ao_botao_mcp(self):
        if not self._pedindo:
            return self._pedir_mcp()
        self._recusar_espera("O usuário parou.")
        self._botao_mcp.setText("Parando…")
        self._botao_mcp.setEnabled(False)
        threading.Thread(target=self._conversa_mcp.parar, daemon=True).start()

    def _pedir_mcp(self):
        texto = self._entrada_mcp.toPlainText().strip()
        if not texto or self._pedindo or self._ocupado or self._pausado.is_set():
            return
        if self._oficina.em_edicao():
            return self._avisar(EDICAO_ABERTA)
        self._entrada_mcp.clear()
        if not self._ao_digitar(texto):
            self._enviar_mcp(texto)

    def _enviar_mcp(self, texto):
        self._aviso_mcp.hide()
        self._adicionar_mcp(_rotulo(texto, "usuario"))
        self._resposta_mcp = None
        self._definir_pedindo(True)
        pedido = self._com_situacao(texto)
        conversa, modelo, nivel = self._conversa_mcp, self._modelo_mcp.currentData(), self._nivel_mcp.currentData()

        def rodar():
            try:
                fim = conversa.pedir(pedido, modelo, nivel, lambda t: self._terminal.emit("texto", {"texto": t}))
                self._terminal.emit("fim", {"inteiro": fim == "pronto", "aviso": "" if fim == "pronto" else
                                       "Parei aqui. O que já foi feito continua na peça."})
            except ErroTerminal as erro:
                self._terminal.emit("fim", {"aviso": str(erro)})
            except Exception as erro:
                self._terminal.emit("fim", {"aviso": f"Algo falhou no Pygmalion: {erro}"})

        threading.Thread(target=rodar, daemon=True).start()

    def _definir_pedindo(self, pedindo):
        self._pedindo = pedindo
        self._botao_mcp.setText("Parar" if pedindo else "Enviar")
        self._botao_mcp.setObjectName("parar" if pedindo else "principal")
        self._botao_mcp.style().unpolish(self._botao_mcp)
        self._botao_mcp.style().polish(self._botao_mcp)
        for item in (self._modelo_mcp, self._nova_mcp):
            item.setEnabled(not pedindo)
        self._nivel_mcp.setEnabled(not pedindo and self._nivel_mcp.count() > 1)
        self._travar_modos(pedindo)
        if pedindo:
            pensando = _rotulo("Pensando…", "ajuda")
            self._adicionar_mcp(pensando)
            self._pensando_mcp = pensando
        elif self._pensando_mcp is not None:
            self._lista_mcp.removeWidget(self._pensando_mcp)
            self._pensando_mcp.deleteLater()
            self._pensando_mcp = None
        self._atualizar_desfazer()
        self._mostrar_conexao()

    def _ao_terminal(self, tipo, dados):
        if tipo in ("modelos", "fim"):
            self._visto.invalidate()  # a presença vista até aqui era do nosso próprio programa
        if tipo == "modelos":
            self._modelos_mcp[dados["ia"]] = dados["lista"]
            if dados["ia"] == self._ia:
                self._mostrar_modelos()
        elif tipo == "texto":
            if self._resposta_mcp is None:
                if not dados["texto"].strip():
                    return
                self._resposta_mcp = self._adicionar_mcp(_rotulo(markdown=True))
                self._resposta_mcp.setProperty("fonte", "")
            fonte = self._resposta_mcp.property("fonte") + dados["texto"]
            self._resposta_mcp.setProperty("fonte", fonte)
            self._resposta_mcp.setText(fonte.strip())
        elif tipo == "fim":
            self._definir_pedindo(False)
            self._resposta_mcp = None
            if dados["aviso"]:
                self._adicionar_mcp(_rotulo(dados["aviso"], "aviso"))
            self._entrada_mcp.setFocus()
            self._ao_acabar(dados.get("inteiro", False))

    def _atender_mcp(self, dados):
        """Roda na thread da ponte."""
        self._mcp.emit("visto", {"cliente": str(dados.get("cliente") or "")[:40]})
        if dados.get("tipo") != "ferramenta":
            return {"texto": "ok"}
        with self._vez:
            if self._pausado.is_set():
                return {"texto": "O usuário parou o trabalho no painel. Espere ele pedir para continuar.", "erro": True}
            nome = str(dados.get("nome"))
            args = dados.get("args") if isinstance(dados.get("args"), dict) else {}
            if not self._privacidade_lida:
                return {"texto": "Peça ao usuário para ler o aviso de privacidade no painel Pygmalion e "
                                 "clicar em Continuar.", "erro": True}
            if nome in NOMES_CONVERSA:
                try:
                    return {"texto": self._executar_na_principal(nome, args)["texto"]}
                except ErroFerramenta as erro:
                    return {"texto": str(erro), "erro": True}
            self._mcp.emit("etapa", {"titulo": descrever(nome, args)})
            try:
                saida = self._executar_na_principal(nome, args)
                self._mcp.emit("ok", {"detalhe": saida.get("resumo", "")})
                self._pausado.wait(PAUSA)
                recado = "" if self._pedindo else self._oficina.recado()
                return {"texto": f"{saida['texto']} {recado}".strip(), "imagem": saida.get("imagem")}
            except ErroFerramenta as erro:
                self._mcp.emit("erro", {"detalhe": str(erro)})
                return {"texto": str(erro), "erro": True}

    def _ao_mcp(self, tipo, dados):
        if tipo == "visto":
            self._visto.start()
            self._cliente = dados["cliente"] or self._cliente
        elif tipo == "aviso":
            self._avisar_mcp(dados["texto"])
            self._ligar.setEnabled(True)
            self._ligado = self._esta_ligado(self._ia)
        elif tipo == "etapa":
            self._areas.setCurrentIndex(1)  # pedido de fora com a escolha de provedor aberta
            self._etapa_atual = Etapa(dados["titulo"])
            self._adicionar_mcp(self._etapa_atual)
            self._resposta_mcp = None  # o próximo texto vem abaixo desta etapa
            self._ocupado = True
            self._travar_modos(True)
        else:
            self._etapa_atual.situacao(tipo, dados["detalhe"])
            self._ocupado = False
            self._travar_modos(self._pedindo)
        self._atualizar_desfazer()
        self._mostrar_conexao()

    # --- conversa -----------------------------------------------------------

    def nova_conversa(self):
        if self._ocupado:
            return
        self._provedor = None
        self._comecar_do_zero()
        self._etapas = {}
        self._resposta = None
        self._gasto_pedido = self._gasto_total = 0.0
        corpo = QtWidgets.QWidget(objectName="conversa")
        self._lista = QtWidgets.QVBoxLayout(corpo)
        self._lista.setContentsMargins(0, 6, 6, 6)
        self._lista.setSpacing(8)
        self._lista.addStretch(1)
        self._rolagem.setWidget(corpo)
        self._vazio = QtWidgets.QWidget()
        coluna = QtWidgets.QVBoxLayout(self._vazio)
        coluna.setContentsMargins(0, 0, 0, 0)
        coluna.addWidget(_rotulo("Que peça vamos fazer?", "titulo"))
        coluna.addWidget(_rotulo("Diga formato e medidas em mm. Alguns exemplos:", "ajuda"))
        for exemplo in EXEMPLOS:
            # Botões não quebram linha; o texto vai num rótulo por cima.
            botao = QtWidgets.QPushButton(objectName="exemplo")
            botao.setAccessibleName(exemplo)
            dentro = QtWidgets.QVBoxLayout(botao)
            dentro.setContentsMargins(10, 8, 10, 8)
            texto = _rotulo(exemplo)
            texto.setAttribute(Qt.WA_TransparentForMouseEvents)
            dentro.addWidget(texto)
            botao.setMinimumHeight(52)
            botao.clicked.connect(lambda _=False, t=exemplo: self._usar_exemplo(t))
            coluna.addWidget(botao)
        self._adicionar(self._vazio)
        self._mostrar_gasto()

    def _usar_exemplo(self, texto):
        self._entrada.setPlainText(texto)
        self._entrada.moveCursor(QtGui.QTextCursor.End)
        self._entrada.setFocus()

    def _adicionar(self, item):
        self._lista.insertWidget(self._lista.count() - 1, item)
        return item

    def _mostrar_gasto(self):
        limite = config.limite_usd()
        self._gasto.setText(f"≈ US$ {self._gasto_pedido:.2f} de {limite:.2f}".replace(".", ","))

    def _ao_trocar_modelo(self):
        modelo = self._modelo.currentData()
        if self._provedor is not None:
            if MODELOS[self._provedor.modelo].provedor == MODELOS[modelo].provedor:
                self._provedor.modelo = modelo
            else:  # cada provedor tem seu formato de histórico
                self._provedor = None
                self._resposta = None
                self._adicionar(_rotulo("Outra IA assumiu. Ela vê a peça, mas não a conversa anterior.", "aviso"))
        try:
            config.gravar({config.MODELO: modelo})
        except OSError:
            pass  # vale para esta sessão mesmo sem gravar

    def _ao_botao(self):
        if self._ocupado:
            self._parar.set()
            self._recusar_espera("O usuário parou.")
            self._botao.setText("Parando…")
            self._botao.setEnabled(False)
            if self._provedor:
                threading.Thread(target=self._provedor.cancelar, daemon=True).start()
        else:
            self._ao_enviar()

    def _ao_enviar(self):
        texto = self._entrada.toPlainText().strip()
        if not texto or self._ocupado:
            return
        if not config.ler().get(config.CHAVES[MODELOS[self._modelo.currentData()].provedor]):
            return self.abrir_config()
        if self._oficina.em_edicao():
            return self._avisar(EDICAO_ABERTA)
        self._entrada.clear()
        if not self._ao_digitar(texto):
            self._enviar_api(texto)

    def _enviar_api(self, texto):
        provedor = MODELOS[self._modelo.currentData()].provedor
        chave = config.ler().get(config.CHAVES[provedor])
        if not chave:
            return self.abrir_config()
        self._vazio.hide()
        self._adicionar(_rotulo(texto, "usuario"))
        self._resposta = None
        self._gasto_pedido = 0.0
        self._mostrar_gasto()
        self._parar.clear()
        self._definir_ocupado(True)
        pedido = self._com_situacao(texto)
        modelo, limite = self._modelo.currentData(), config.limite_usd()
        threading.Thread(target=self._trabalhar, args=(pedido, chave, modelo, limite), daemon=True).start()

    def _definir_ocupado(self, ocupado):
        self._ocupado = ocupado
        self._botao.setText("Parar" if ocupado else "Enviar")
        self._botao.setObjectName("parar" if ocupado else "principal")
        self._botao.style().unpolish(self._botao)
        self._botao.style().polish(self._botao)
        self._botao.setEnabled(True)
        for item in (self._modelo, self._nova, self._ajustes):
            item.setEnabled(not ocupado)
        self._travar_modos(ocupado)
        if ocupado:
            self._pensando = self._adicionar(_rotulo("Pensando…", "ajuda"))
        else:
            self._pensando.deleteLater()
        self._atualizar_desfazer()

    # --- fora da thread principal --------------------------------------------

    def _trabalhar(self, pedido, chave, modelo, limite):
        try:
            if self._provedor is None:
                self._provedor = self._criar_provedor(chave, modelo)
            fim = conduzir(
                self._provedor, pedido, self._executar_na_principal,
                lambda tipo, **dados: self._aviso.emit(tipo, dados), self._parar, limite, PAUSA)
            self._fim.emit(fim, "")
        except ErroProvedor as erro:
            self._fim.emit("erro", str(erro))
        except Exception as erro:
            self._fim.emit("erro", f"Algo falhou no Pygmalion: {erro}")

    def _executar_na_principal(self, nome, args):
        """O FreeCAD só aceita mudanças pela thread principal."""
        tarefa = {"nome": nome, "args": args, "pronta": threading.Event()}
        self._tarefa.emit(tarefa)
        tarefa["pronta"].wait()
        if "erro" in tarefa:
            raise tarefa["erro"]
        return tarefa["saida"]

    # --- de volta à thread principal ------------------------------------------

    def _ao_executar(self, tarefa):
        nome, args = tarefa["nome"], tarefa["args"]
        try:
            if nome in NOMES_CONVERSA:
                tarefa["saida"] = self._mostrar_cartao(nome, args)
            else:
                if nome == "ler_peca" and self._ponte is not None and not self._pedindo:
                    if self._oficina.adotar_da_tela():  # pedido de outro aplicativo
                        self._esquecer_feitas()
                        self._plano_aprovado = False
                self._conferir_plano(nome)
                if self._precisa_confirmar(nome) and not tarefa.get("confirmada"):
                    return self._pedir_confirmacao(tarefa)
                tarefa["saida"] = self._oficina.executar(nome, args)
                self._oficina.mostrar(girar=nome in ("nova_peca", "criar_esboco"))
                self._anotar_feita(nome, args)
        except ErroFerramenta as erro:
            tarefa["erro"] = erro
        except Exception as erro:
            tarefa["erro"] = ErroFerramenta(f"Falha inesperada: {erro}")
        tarefa["pronta"].set()

    # --- plano e perguntas ----------------------------------------------------

    def _mostrar_cartao(self, nome, args):
        origem = "mcp" if self._pedindo else "fora" if self._ponte is not None else "api"
        if nome == "perguntar_medidas":
            perguntas = [{"pergunta": str(p["pergunta"]).strip(), "sugestao": str(p.get("sugestao") or "").strip()}
                         for p in self._itens(args, "perguntas")][:4]
            if origem == "fora":
                return {"texto": "Faça essas perguntas ao usuário na sua conversa com ele e espere a resposta."}
            cartao = Perguntas(perguntas, self._ao_responder)
            texto = "As perguntas estão no painel. Termine a resposta agora; o usuário responde na próxima mensagem."
        else:
            etapas = args.get("etapas")
            if not isinstance(etapas, list) or not etapas:
                raise ErroFerramenta("Informe as etapas do plano.")
            medidas = [{"nome": str(m["nome"]), "valor": str(m["valor"]), "origem": m.get("origem")}
                       for m in self._itens(args, "medidas", vazio=True)]
            plano = {"nome": str(args.get("nome") or "peça"), "resumo": str(args.get("resumo") or ""),
                     "medidas": medidas, "etapas": [str(e) for e in etapas]}
            por_etapa = config.ler().get(config.POR_ETAPA) == "sim"
            cartao = Plano(plano, por_etapa, self._ao_aprovar, self._ao_mudar_plano)
            texto = "O plano está no painel. Termine a resposta agora, sem montar nada: espere a aprovação."
            if origem == "fora":
                texto += " Peça ao usuário para clicar em Montar no painel do FreeCAD e avisar você aqui."
        self._encerrar_cartao("Trocado por outro.")
        self._plano_aprovado = False
        self._cartao, self._origem_cartao = cartao, origem
        if origem == "api":
            self._resposta = None
            self._adicionar(cartao)
            self._lista.removeWidget(self._pensando)
            self._adicionar(self._pensando)
        else:
            self._resposta_mcp = None
            self._areas.setCurrentIndex(1)
            self._adicionar_mcp(cartao)
        return {"texto": texto, "espera": True}

    @staticmethod
    def _itens(args, chave, vazio=False):
        itens = args.get(chave)
        nomes = {"perguntas": ("pergunta",), "medidas": ("nome", "valor")}[chave]
        if not isinstance(itens, list) or not (itens or vazio) or not all(
                isinstance(i, dict) and all(i.get(n) for n in nomes) for i in itens):
            raise ErroFerramenta(f"Argumento '{chave}' inválido.")
        return itens

    def _encerrar_cartao(self, texto):
        if self._cartao is not None:
            self._cartao.encerrar(texto)
            self._cartao = None

    def _ao_aprovar(self, por_etapa):
        if self._oficina.em_edicao():
            return self._avisar(EDICAO_ABERTA)
        origem = self._origem_cartao
        try:
            config.gravar({config.POR_ETAPA: "sim" if por_etapa else "nao"})
        except OSError:
            pass
        self._por_etapa = por_etapa
        self._plano_aprovado, self._peca_do_plano, self._sem_confirmar = True, False, False
        if origem == "fora":
            return self._encerrar_cartao("Aprovado. Avise a IA, no outro aplicativo, para continuar.")
        self._encerrar_cartao("Aprovado.")
        self._responder("Plano aprovado. Pode montar.")

    def _avisar(self, texto):
        aviso = _rotulo(texto, "aviso")
        if self._ponte is None:
            self._vazio.hide()
            self._adicionar(aviso)
        else:
            self._adicionar_mcp(aviso)

    def _mostrar_peca(self):
        """Diz em que peça o pedido vai mexer, antes de enviar."""
        parado = not (self._ocupado or self._pedindo)
        nome = self._oficina.nome_da_peca(da_tela=parado)
        for item in self._rotulos_peca:
            item.setText(f"Peça na tela: {nome}" if nome else "Peça nova")

    def _ao_mudar_plano(self):
        entrada = self._entrada if self._ponte is None else self._entrada_mcp
        entrada.setPlaceholderText("O que você quer mudar no plano?")
        entrada.setFocus()

    def _ao_responder(self, respostas):
        if respostas is None or self._cartao is None:
            return
        self._encerrar_cartao("Respondido.")
        self._responder("\n".join(f"{p} {r}" for p, r in respostas))

    def _responder(self, texto):
        """Manda a resposta do cartão, agora ou quando a IA terminar de falar."""
        if self._ocupado or self._pedindo:
            self._na_fila = texto
        elif self._ponte is None:
            self._enviar_api(texto)
        elif self._pausado.is_set():
            self._entrada_mcp.setPlainText(texto)
        else:
            self._enviar_mcp(texto)

    def _ao_digitar(self, texto):
        """Trata o cartão aberto. Devolve True se o texto já foi resolvido como aprovação."""
        for entrada in (self._entrada, self._entrada_mcp):
            entrada.setPlaceholderText("Descreva a peça ou a mudança…")
        if isinstance(self._cartao, Plano) and self._origem_cartao != "fora" and APROVA.fullmatch(texto):
            self._ao_aprovar(self._cartao.por_etapa())
            return True
        self._encerrar_cartao("Respondido na conversa.")
        if not self._interrompido:  # "continue" segue com o plano que já valia
            self._plano_aprovado = False
        self._sem_confirmar = False
        if self._oficina.adotar_da_tela():
            self._esquecer_feitas()  # as etapas anteriores são de outra peça
            self._plano_aprovado = False
        return False

    def _ao_acabar(self, inteiro):
        """Fim de um pedido feito no painel."""
        self._interrompido = not inteiro
        self._recusar_espera("O pedido terminou.")
        texto, self._na_fila = self._na_fila, ""
        if texto and inteiro:
            self._responder(texto)

    def _com_situacao(self, texto):
        situacao = f"{self._oficina.estado()} {self._oficina.recado()}".strip()
        return f"[Situação atual da peça] {situacao}\n\n{texto}" if situacao else texto

    def _conferir_plano(self, nome):
        if nome not in MUDAM_FORMA and not (nome == "definir_parametros" and not self._oficina.tem_solido()):
            return
        if not self._plano_aprovado:
            raise ErroFerramenta(
                "O plano ainda espera a aprovação do usuário no painel. Termine a resposta agora."
                if isinstance(self._cartao, Plano) else
                "Falta a aprovação do usuário. Use propor_plano e termine a resposta.")
        if nome == "nova_peca" and self._peca_do_plano:
            raise ErroFerramenta("O plano aprovado já tem a peça dele. Para outra peça, use propor_plano.")

    # --- confirmação por etapa --------------------------------------------------

    def _precisa_confirmar(self, nome):
        return self._por_etapa and not self._sem_confirmar and nome not in ("verificar_modelo", "exportar", "ler_peca", "usar_corpo")

    def _pedir_confirmacao(self, tarefa):
        self._esperando = tarefa
        self._etapa_atual.perguntar(detalhar(tarefa["nome"], tarefa["args"]), self._ao_confirmar)
        if self._ponte is not None:
            QtCore.QTimer.singleShot(ESPERA_FORA_MS, self, lambda: self._esperando is tarefa and self._recusar_espera(
                "O usuário não respondeu a tempo. Termine a resposta e espere ele pedir para continuar."))

    def _ao_confirmar(self, resposta):
        if resposta == "nao":
            return self._recusar_espera("O usuário não quis esta etapa. Termine a resposta e pergunte o que mudar.")
        self._sem_confirmar = self._sem_confirmar or resposta == "todas"
        tarefa, self._esperando = self._esperando, None
        if tarefa is not None:
            tarefa["confirmada"] = True
            self._ao_executar(tarefa)

    def _recusar_espera(self, motivo):
        tarefa, self._esperando = self._esperando, None
        if tarefa is not None:
            tarefa["erro"] = ErroFerramenta(motivo)
            tarefa["pronta"].set()

    # --- desfazer ---------------------------------------------------------------

    def _comecar_do_zero(self):
        self._esquecer_feitas()
        self._encerrar_cartao("Cancelado.")
        self._na_fila = ""
        self._plano_aprovado = self._peca_do_plano = self._interrompido = self._sem_confirmar = False
        self._oficina = Oficina()

    def _esquecer_feitas(self):
        for cartao, _ in self._feitas:
            cartao.oferecer("Desfazer", None)
        self._feitas = []
        self._trocar_conferencia(None)

    def _anotar_feita(self, nome, args):
        if nome == "nova_peca":
            self._peca_do_plano = True
            self._esquecer_feitas()  # as etapas anteriores são de outro documento
        elif nome == "verificar_modelo":
            self._trocar_conferencia(self._etapa_atual)
        elif nome not in SEM_TRANSACAO:
            self._feitas.append((self._etapa_atual, self._oficina.nome_transacao(nome, args)))

    def _trocar_conferencia(self, cartao):
        if self._conferencia is not None:
            self._conferencia.oferecer("Exportar", None)
        self._conferencia = cartao

    def _ao_exportar(self):
        if self._ocupado or self._pedindo:
            return
        try:
            pasta = pasta_exportacao()
            sugestao = (pasta if pasta.is_dir() else pasta.parent) / f"{self._oficina.nome_arquivo()}.step"
            caminho, filtro = QtWidgets.QFileDialog.getSaveFileName(
                self, "Exportar peça", str(sugestao), "STEP, para CAD e usinagem (*.step);;STL, para impressão 3D (*.stl)")
            if not caminho:
                return
            if not caminho.lower().endswith((".step", ".stp", ".stl")):
                caminho += ".stl" if "stl" in filtro.lower() else ".step"
            self._oficina.exportar_para(caminho)
            texto, nome = f"Peça salva em {caminho}", "ajuda"
        except (ErroFerramenta, OSError) as erro:
            texto, nome = f"Não consegui exportar. {erro}", "aviso"
        (self._adicionar if self._ponte is None else self._adicionar_mcp)(_rotulo(texto, nome))

    def _atualizar_desfazer(self):
        """Só a última etapa feita mostra o botão, e só com a IA parada."""
        livre = not (self._ocupado or self._pedindo)
        for i, (cartao, _) in enumerate(self._feitas):
            cartao.oferecer("Desfazer", self._ao_desfazer if livre and i == len(self._feitas) - 1 else None,
                            "Desfaz esta etapa, a última feita na peça")
        if self._conferencia is not None:
            self._conferencia.oferecer(
                "Exportar", self._ao_exportar if livre and self._oficina.tem_solido() else None,
                "Salva a peça em STEP ou STL")

    def _ao_desfazer(self):
        if self._ocupado or self._pedindo or not self._feitas:
            return
        if self._oficina.em_edicao():
            return self._avisar(EDICAO_ABERTA)
        aviso = ""
        try:
            cartao, nome = self._feitas[-1]
            topo = self._oficina.ultima_mudanca()
            if topo == nome:
                self._oficina.desfazer()
                self._oficina.mostrar()
            elif topo and not topo.startswith("Pygmalion: "):
                aviso = "A última mudança foi feita por você no FreeCAD. Use Ctrl+Z para desfazê-la primeiro."
            # Nos outros casos a etapa já tinha sido desfeita à mão: só atualiza o cartão.
            if not aviso:
                self._feitas.pop()
                cartao.oferecer("Desfazer", None)
                cartao.situacao("desfeita", "Desfeita por você.")
        except ErroFerramenta:
            self._esquecer_feitas()
            aviso = "A peça foi fechada, então não há o que desfazer."
        if aviso:
            (self._adicionar if self._ponte is None else self._adicionar_mcp)(_rotulo(aviso, "aviso"))
        self._atualizar_desfazer()

    # --- andamento da conversa ----------------------------------------------------

    def _ao_avisar(self, tipo, dados):
        if tipo == "texto":
            if self._resposta is None:
                if not dados["texto"].strip():
                    return
                self._resposta = self._adicionar(_rotulo(markdown=True))
                self._resposta.setProperty("fonte", "")
            fonte = self._resposta.property("fonte") + dados["texto"]
            self._resposta.setProperty("fonte", fonte)
            self._resposta.setText(fonte.strip())
        elif tipo == "etapa":
            self._resposta = None  # o próximo texto vem abaixo desta etapa
            self._etapas[dados["id"]] = self._etapa_atual = self._adicionar(Etapa(dados["titulo"]))
        elif tipo in ("etapa_ok", "etapa_erro"):
            self._etapas[dados["id"]].situacao(tipo.split("_")[1], dados["detalhe"])
        elif tipo == "gasto":
            self._gasto_pedido += dados["valor"]
            self._gasto_total += dados["valor"]
            self._mostrar_gasto()
        self._lista.removeWidget(self._pensando)
        self._adicionar(self._pensando)

    def _ao_terminar(self, fim, erro):
        self._definir_ocupado(False)
        mensagens = {
            "parado": "Parei aqui. O que já foi feito continua na peça.",
            "limite": "Cheguei no limite deste pedido. A peça está como você vê. Mande “continue” para seguir.",
            "erro": erro,
        }
        if fim in mensagens:
            self._adicionar(_rotulo(mensagens[fim], "aviso"))
        self._entrada.setFocus()
        self._ao_acabar(fim == "pronto")


def criar_dock(janela, criar_provedor=provedor_do_modelo):
    dock = QtWidgets.QDockWidget("Pygmalion", janela)
    dock.setObjectName("Pygmalion_Dock")
    painel = Painel(criar_provedor)
    dock.setWidget(painel)
    QtWidgets.QApplication.instance().aboutToQuit.connect(painel.desligar)
    janela.addDockWidget(Qt.RightDockWidgetArea, dock)
    janela.resizeDocks([dock], [380], Qt.Horizontal)
    return dock
