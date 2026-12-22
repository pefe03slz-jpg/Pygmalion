"""Configuração lida e gravada no arquivo .env do projeto."""
import os
from pathlib import Path

PASTA_ADDON = Path(os.path.realpath(__file__)).parent.parent
_projeto = PASTA_ADDON.parent.parent
# Instalado por atalho (junction), o .env fica na raiz do projeto.
# Copiado à mão para a pasta Mod, fica dentro do próprio addon.
RAIZ = _projeto if (_projeto / ".env.example").is_file() else PASTA_ADDON
PASTA_VENDOR = PASTA_ADDON / "vendor"

CHAVES = {"claude": "ANTHROPIC_API_KEY", "opencode": "OPENCODE_API_KEY"}
MODELO = "PYGMALION_MODELO"
MODO = "PYGMALION_MODO"
PROVEDOR_MCP = "PYGMALION_PROVEDOR_MCP"
MODELO_AGY = "PYGMALION_MODELO_ANTIGRAVITY"
MODELO_CLAUDE_CODE = "PYGMALION_MODELO_CLAUDE_CODE"
NIVEL_AGY = "PYGMALION_RACIOCINIO_ANTIGRAVITY"
NIVEL_CLAUDE_CODE = "PYGMALION_RACIOCINIO_CLAUDE_CODE"
PRIVACIDADE = "PYGMALION_AVISO_PRIVACIDADE"
POR_ETAPA = "PYGMALION_CONFIRMAR_ETAPAS"
LIMITE = "PYGMALION_LIMITE_USD"
LIMITE_PADRAO = 0.50


def arquivo_env():
    return RAIZ / ".env"


def _nome_da_linha(linha):
    texto = linha.strip()
    if not texto or texto.startswith("#") or "=" not in texto:
        return None
    return texto.split("=", 1)[0].strip()


def ler():
    try:
        linhas = arquivo_env().read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return {}
    valores = {}
    for linha in linhas:
        nome = _nome_da_linha(linha)
        if nome:
            valores[nome] = linha.split("=", 1)[1].strip().strip("\"'")
    return valores


def gravar(novos):
    """Atualiza só as chaves informadas e preserva o resto do arquivo."""
    novos = {nome: str(valor).strip() for nome, valor in novos.items()}
    if any("\n" in v or "\r" in v for v in novos.values()):
        raise ValueError("O valor não pode ter quebra de linha.")
    caminho = arquivo_env()
    origem = caminho if caminho.exists() else RAIZ / ".env.example"
    linhas = origem.read_text(encoding="utf-8-sig").splitlines() if origem.exists() else []
    faltando = dict(novos)
    for i, linha in enumerate(linhas):
        nome = _nome_da_linha(linha)
        if nome in novos:
            linhas[i] = f"{nome}={novos[nome]}"
            faltando.pop(nome, None)
    linhas += [f"{nome}={valor}" for nome, valor in faltando.items()]
    temporario = caminho.with_name(".env.tmp")  # também coberto pelo .gitignore
    temporario.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    os.replace(temporario, caminho)


def limite_usd():
    try:
        valor = float(ler().get(LIMITE, "").replace(",", "."))
    except ValueError:
        return LIMITE_PADRAO
    return valor if 0 < valor < 1000 else LIMITE_PADRAO
