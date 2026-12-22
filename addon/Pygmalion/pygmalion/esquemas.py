"""O que a IA pode pedir. Não importa o FreeCAD: o servidor MCP também usa."""


def _objeto(propriedades, opcionais=()):
    return {
        "type": "object",
        "properties": propriedades,
        "required": [p for p in propriedades if p not in opcionais],
        "additionalProperties": False,
    }


_MEDIDA = {
    "type": "string",
    "description": "Medida em mm: número, parâmetro ou conta com + - * / ( ). Ex.: 'largura/2 - 10'.",
}
_TEXTO = {"type": "string"}
_PLANO = {
    "type": "string",
    "enum": ["XY", "XZ", "YZ"],
    "description": "Plano do desenho. Normais: XY aponta para +Z, XZ para -Y, YZ para +X.",
}
_DESLOCAMENTO = {**_MEDIDA, "description": "Distância do plano ao longo da normal. Use '0' para o próprio plano."}
_PONTO = _objeto({"x": _MEDIDA, "y": _MEDIDA})

# Estas falam com o usuário no painel e não mexem na peça.
CONVERSA = [
    {
        "name": "perguntar_medidas",
        "description": "Pergunta ao usuário medidas que mudam a função da peça e que ele não informou, como posição "
        "de furos, encaixes e folgas. Junte todas numa chamada, no máximo 4, e termine a resposta: as respostas "
        "chegam na próxima mensagem. Não use para medidas secundárias.",
        "input_schema": _objeto({
            "perguntas": {
                "type": "array",
                "items": _objeto({
                    "pergunta": {**_TEXTO, "description": "Curta e sem jargão."},
                    "sugestao": {**_TEXTO, "description": "Valor razoável com unidade, ou vazio se não houver."},
                }),
            }
        }),
    },
    {
        "name": "propor_plano",
        "description": "Mostra o plano ao usuário para ele aprovar no painel. Obrigatório antes de criar ou somar "
        "formas à peça; dispensável para só mudar medidas de uma peça pronta. Também vale para mover, remover ou unir partes. Depois de chamar, termine a resposta: "
        "a aprovação chega na próxima mensagem.",
        "input_schema": _objeto({
            "nome": {**_TEXTO, "description": "Nome curto da peça ou da mudança."},
            "resumo": {**_TEXTO, "description": "Uma frase sobre o que será feito."},
            "medidas": {
                "type": "array",
                "items": _objeto({
                    "nome": {**_TEXTO, "description": "Nome legível. Ex.: Diâmetro do furo."},
                    "valor": {**_TEXTO, "description": "Com unidade. Ex.: 12 mm."},
                    "origem": {"type": "string", "enum": ["pedida", "escolhida"],
                               "description": "'pedida' se veio do usuário; 'escolhida' se foi decisão sua."},
                }),
            },
            "etapas": {"type": "array", "items": _TEXTO, "description": "Etapas curtas, na ordem."},
        }),
    },
]

_REGRA = {
    "type": "string",
    "description": "'0' não move. Um número ou conta anda essa distância em mm. Em relação à referência: 'centro' "
    "alinha os centros; 'encostar_depois' põe logo depois dela (em Z, em cima); 'encostar_antes', logo antes "
    "(em Z, embaixo); 'alinhar_inicio' e 'alinhar_fim' igualam as bordas de menor e de maior coordenada.",
}

MODELAGEM = [
    {
        "name": "ler_peca",
        "description": "Descreve a peça que está na tela, feita ou não por você: corpos, etapas, esboços, medidas, "
        "posições e o que o usuário selecionou. Use antes de mexer numa peça que já existe, se a descrição não veio "
        "no pedido.",
        "input_schema": _objeto({}),
    },
    {
        "name": "usar_corpo",
        "description": "Escolhe em qual corpo entram as próximas etapas, quando a peça tem mais de um.",
        "input_schema": _objeto({"corpo": _TEXTO}),
    },
    {
        "name": "posicionar",
        "description": "Move ou gira partes que já existem, sem mudar as medidas delas: extrusões, corpos ou sólidos. "
        "Vários objetos andam juntos, como um grupo. Extrusões do mesmo corpo se unem sozinhas ao encostar.",
        "input_schema": _objeto({
            "objetos": {"type": "array", "items": _TEXTO, "description": "Nomes vistos em ler_peca."},
            "referencia": {**_TEXTO, "description": "Objeto parado que serve de referência. Vazio se só deslocar."},
            "x": _REGRA, "y": _REGRA, "z": _REGRA,
            "giro": _objeto({
                "eixo": {"type": "string", "enum": ["X", "Y", "Z"]},
                "angulo": {"type": "number", "description": "Graus, em volta do centro do grupo. Acontece antes de mover."},
            }),
        }, opcionais=("referencia", "giro")),
    },
    {
        "name": "mudar_medida",
        "description": "Muda uma medida de uma etapa ou esboço que já existe. Para medidas da planilha, use "
        "definir_parametros.",
        "input_schema": _objeto({
            "objeto": {**_TEXTO, "description": "Nome visto em ler_peca."},
            "medida": {**_TEXTO, "description": "Como aparece em ler_peca. Ex.: 'Length', ou 'cota8' num esboço."},
            "valor": _MEDIDA,
        }),
    },
    {
        "name": "remover",
        "description": "Tira etapas da peça, como furos ou filetes. Só quando o usuário pedir. Etapas que dependem umas "
        "das outras, como filetes em sequência, saem juntas: mande todas na mesma chamada.",
        "input_schema": _objeto({
            "objetos": {"type": "array", "items": _TEXTO, "description": "Nomes vistos em ler_peca, em qualquer ordem."}}),
    },
    {
        "name": "unir_corpos",
        "description": "Une corpos diferentes, já encostados, num só. O primeiro recebe os outros.",
        "input_schema": _objeto({"nome": _TEXTO, "corpos": {"type": "array", "items": _TEXTO}}),
    },
    {
        "name": "nova_peca",
        "description": "Abre um documento novo e vazio para a peça. Use uma vez, antes das outras "
        "ferramentas, ou quando o usuário pedir outra peça. Não mexe nos documentos já abertos.",
        "input_schema": _objeto({"nome": {**_TEXTO, "description": "Nome curto da peça."}}),
    },
    {
        "name": "definir_parametros",
        "description": "Cria ou altera medidas na planilha da peça. O modelo recalcula sozinho. "
        "É também a forma certa de mudar uma medida depois que a peça está pronta.",
        "input_schema": _objeto({
            "parametros": {
                "type": "array",
                "items": _objeto({
                    "nome": {**_TEXTO, "description": "Minúsculas sem acento, 3 letras ou mais. Ex.: diametro_furo."},
                    "valor": {**_TEXTO, "description": "Número, ou conta com parâmetros já definidos."},
                    "unidade": {"type": "string", "enum": ["mm", "sem_unidade"]},
                    "descricao": _TEXTO,
                }),
            }
        }),
    },
    {
        "name": "criar_esboco",
        "description": "Desenha contornos fechados, já totalmente restritos, para extrudar depois. "
        "As coordenadas são relativas à origem do plano. Contornos internos viram vazios.",
        "input_schema": _objeto({
            "nome": _TEXTO,
            "plano": _PLANO,
            "deslocamento": _DESLOCAMENTO,
            "retangulos": {
                "type": "array",
                "items": _objeto({"centro_x": _MEDIDA, "centro_y": _MEDIDA, "largura": _MEDIDA, "altura": _MEDIDA}),
            },
            "circulos": {
                "type": "array",
                "items": _objeto({"centro_x": _MEDIDA, "centro_y": _MEDIDA, "diametro": _MEDIDA}),
            },
            "poligonos": {
                "type": "array",
                "description": "Contornos de lados retos, como um perfil em L. O último ponto liga ao primeiro.",
                "items": _objeto({"pontos": {"type": "array", "items": _PONTO}}),
            },
        }, opcionais=("retangulos", "circulos", "poligonos")),
    },
    {
        "name": "extrudar",
        "description": "Dá volume a um esboço, somando material à peça.",
        "input_schema": _objeto({
            "nome": _TEXTO,
            "esboco": {**_TEXTO, "description": "Nome devolvido por criar_esboco."},
            "comprimento": _MEDIDA,
            "sentido": {"type": "string", "enum": ["normal", "contrario", "simetrico"]},
        }),
    },
    {
        "name": "furar",
        "description": "Abre um ou mais furos redondos de mesmo diâmetro. Furo passante atravessa a peça toda. "
        "Furo cego começa no plano deslocado: para furar de cima, desloque até a face de cima e use "
        "sentido 'contrario'. Com rebaixo para a cabeça do parafuso, o plano deslocado precisa ser a face por onde "
        "ela entra, mesmo em furo passante.",
        "input_schema": _objeto({
            "nome": _TEXTO,
            "plano": _PLANO,
            "deslocamento": _DESLOCAMENTO,
            "centros": {"type": "array", "items": _PONTO},
            "diametro": _MEDIDA,
            "passante": {"type": "boolean"},
            "profundidade": {**_MEDIDA, "description": "Só para furo cego."},
            "sentido": {"type": "string", "enum": ["normal", "contrario"], "description": "Só para furo cego ou com rebaixo."},
            "rebaixo": _objeto({
                "tipo": {"type": "string", "enum": ["cilindrico", "conico"],
                         "description": "Cilíndrico para cabeça reta, como Allen; cônico (90 graus) para cabeça chata."},
                "diametro": _MEDIDA,
                "profundidade": {**_MEDIDA, "description": "Só para o cilíndrico."},
            }, opcionais=("profundidade",)),
        }, opcionais=("profundidade", "sentido", "rebaixo")),
    },
    {
        "name": "repetir",
        "description": "Repete furos ou volumes já feitos: em linha, em círculo em volta de um eixo que passa pela "
        "origem, ou espelhados. Ideal para furos em volta de uma flange. Não repete filetes nem chanfros.",
        "input_schema": _objeto({
            "nome": _TEXTO,
            "etapas": {"type": "array", "items": _TEXTO, "description": "Nomes devolvidos por extrudar ou furar."},
            "tipo": {"type": "string", "enum": ["linear", "circular", "espelho"]},
            "eixo": {"type": "string", "enum": ["X", "Y", "Z"],
                     "description": "Linear: direção. Circular: eixo de giro. Espelho: direção que inverte."},
            "quantidade": {**_TEXTO, "description": "Total, contando o original: número ou parâmetro sem unidade. "
                           "Não se aplica ao espelho."},
            "espacamento": {**_MEDIDA, "description": "Só linear: distância entre um e o próximo."},
            "sentido": {"type": "string", "enum": ["normal", "contrario"], "description": "Só linear."},
        }, opcionais=("quantidade", "espacamento", "sentido")),
    },
    {
        "name": "acabar_bordas",
        "description": "Arredonda (filete) ou chanfra bordas da peça. Escolhe as bordas que atendem a todos os filtros. "
        "Deixe para o fim, depois de volumes, furos e repetições.",
        "input_schema": _objeto({
            "nome": _TEXTO,
            "tipo": {"type": "string", "enum": ["filete", "chanfro"]},
            "medida": {**_MEDIDA, "description": "Raio do filete ou lado do chanfro, em mm."},
            "direcao": {"type": "string", "enum": ["qualquer", "x", "y", "z", "circular"],
                        "description": "Retas paralelas a um eixo, ou circulares. Ex.: 'z' pega os cantos em pé."},
            "lado": {"type": "string", "enum": ["qualquer", "topo", "base", "direita", "esquerda", "frente", "tras"],
                     "description": "Só bordas nessa face extrema. Topo +Z, direita +X, trás +Y."},
            "perto_de": {
                "type": "array",
                "description": "Opcional. Pontos sobre as bordas desejadas, um por borda, para escolher só elas.",
                "items": _objeto({"x": _MEDIDA, "y": _MEDIDA, "z": _MEDIDA}),
            },
        }, opcionais=("perto_de",)),
    },
    {
        "name": "exportar",
        "description": "Salva a peça em arquivo, na pasta Pygmalion dos Documentos. Use só se o usuário pedir. "
        "STEP para outros programas de CAD e usinagem; STL para impressão 3D.",
        "input_schema": _objeto({
            "formatos": {"type": "array", "items": {"type": "string", "enum": ["step", "stl"]}},
        }),
    },
    {
        "name": "verificar_modelo",
        "description": "Mede a peça, procura erros e devolve uma imagem. Use ao terminar.",
        "input_schema": _objeto({}),
    },
]

ESQUEMAS = CONVERSA + MODELAGEM
NOMES_CONVERSA = {e["name"] for e in CONVERSA}
NOMES_MODELAGEM = {e["name"] for e in MODELAGEM}


def descrever(nome, args):
    """Título da etapa, mostrado no painel."""
    rotulo = str(args.get("nome", ""))
    alvos = args.get("objetos") if isinstance(args.get("objetos"), list) else [args.get("objeto") or args.get("corpo")]
    rotulo = rotulo or (f"{len(alvos)} etapas" if len(alvos) > 3 else ", ".join(str(a) for a in alvos if a))
    titulos = {
        "ler_peca": "Leitura da peça",
        "usar_corpo": "Corpo em uso",
        "posicionar": "Posição",
        "mudar_medida": "Medida",
        "remover": "Remoção",
        "unir_corpos": "União",
        "nova_peca": "Nova peça",
        "definir_parametros": "Medidas na planilha",
        "criar_esboco": "Esboço",
        "extrudar": "Extrusão",
        "furar": "Furo",
        "repetir": "Repetição",
        "acabar_bordas": "Chanfro" if args.get("tipo") == "chanfro" else "Filete",
        "exportar": "Exportação",
        "verificar_modelo": "Conferência final",
    }
    titulo = titulos.get(nome, nome)
    return f"{titulo}: {rotulo}" if rotulo else titulo


def detalhar(nome, args):
    """O que a etapa vai fazer, para o usuário confirmar antes."""
    def cada(chave):
        valor = args.get(chave)
        return [i for i in valor if isinstance(i, dict)] if isinstance(valor, list) else []

    if nome == "definir_parametros":
        return "\n".join(f"{p.get('nome')} = {p.get('valor')}" for p in cada("parametros"))
    if nome == "criar_esboco":
        formas = [f"{len(cada(c))} {t}" for c, t in (
            ("retangulos", "retângulo(s)"), ("circulos", "círculo(s)"), ("poligonos", "polígono(s)")) if cada(c)]
        return f"{', '.join(formas)} no plano {args.get('plano')}"
    if nome == "posicionar":
        em_relacao = f", em relação a {args.get('referencia')}" if args.get("referencia") else ""
        return f"X: {args.get('x')}, Y: {args.get('y')}, Z: {args.get('z')}{em_relacao}".replace("_", " ")
    if nome == "remover":
        etapas = args.get("objetos")
        return ", ".join(map(str, etapas)) if isinstance(etapas, list) else ""
    if nome == "mudar_medida":
        return f"{args.get('medida')} = {args.get('valor')}"
    if nome == "extrudar":
        return f"Comprimento: {args.get('comprimento')}"
    if nome == "furar":
        fundo = "passante" if args.get("passante") else f"profundidade {args.get('profundidade')}"
        return f"{len(cada('centros'))} furo(s), diâmetro {args.get('diametro')}, {fundo}" + (
            ", com rebaixo" if args.get("rebaixo") else "")
    if nome == "repetir":
        etapas = args.get("etapas")
        vezes = f", {args.get('quantidade')} no total" if args.get("quantidade") else ""
        return f"{', '.join(map(str, etapas)) if isinstance(etapas, list) else ''}: {args.get('tipo')}{vezes}"
    if nome == "acabar_bordas":
        return f"Medida: {args.get('medida')}"
    return ""
