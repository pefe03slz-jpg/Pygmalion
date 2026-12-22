"""Pedidos do painel pelo Claude Code, com a conta do usuário.

Roda o programa oficial, sem tocar no login nem na configuração dele. A conexão com o
Pygmalion vale só para o pedido, e as ferramentas próprias do Claude Code ficam desligadas.
"""
import json

from . import conectar, config, terminal
from .instrucoes import INSTRUCOES_MCP
from .ponte import arquivo_sessao

NOME = "Claude"
MODELO, NIVEL = config.MODELO_CLAUDE_CODE, config.NIVEL_CLAUDE_CODE
PADRAO = terminal.Modelo("", "Padrão da conta", tuple(terminal.NIVEIS))
PROGRAMA = "Claude Code"
SITE = "https://code.claude.com/docs/en/setup"
FALTA = (f"Para usar o Claude, instale o [{PROGRAMA}]({SITE}), rode `claude` uma vez "
         "no terminal para entrar na sua conta e reabra o FreeCAD.")


def comando():
    """Comando para iniciar o Claude Code, ou None se não estiver instalado."""
    programa = conectar.programa_claude()
    return [programa] if programa else None


def modelos():
    """O Claude Code não lista os modelos da conta: ao sair versão nova, atualize aqui."""
    return [terminal.Modelo(codigo, nome, tuple(terminal.NIVEIS)) for codigo, nome in (
        ("claude-fable-5-2", "Fable 5.2"), ("claude-opus-5-6", "Opus 5.6"),
        ("claude-sonnet-5-6", "Sonnet 5.6"), ("claude-haiku-5-5", "Haiku 5.5"))]


class Conversa(terminal.Conversa):
    nome = NOME

    def _preparar(self, texto, modelo, nivel):
        base = comando()
        if not base:
            raise terminal.ErroTerminal("Não achei o Claude Code neste computador.")
        python, servidor = conectar.comando()
        pasta = arquivo_sessao().parent
        # Em arquivos porque, instalado pelo npm, o programa é um .cmd e não aceita estes textos como argumento.
        ligacao, instrucoes = pasta / "claude-mcp.json", pasta / "claude-instrucoes.md"
        try:
            ligacao.write_text(
                json.dumps({"mcpServers": {conectar.NOME: {"command": python, "args": [servidor]}}}), encoding="utf-8")
            instrucoes.write_text(INSTRUCOES_MCP, encoding="utf-8")
        except OSError as erro:
            raise terminal.ErroTerminal(f"Não consegui preparar o pedido: {erro}") from erro
        args = [*base, "--print", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                "--mcp-config", str(ligacao), "--strict-mcp-config", "--system-prompt-file", str(instrucoes),
                "--tools", "", "--allowedTools", f"mcp__{conectar.NOME}", "--permission-mode", "dontAsk",
                "--setting-sources", "", "--disable-slash-commands"]
        if modelo:
            args += ["--model", modelo]
        if nivel:
            args += ["--effort", nivel]
        if self._id:
            args += ["--resume", self._id]
        return args, texto

    def _ler(self, evento, ao_texto):
        tipo = evento.get("type")
        if tipo == "stream_event":
            parte = evento.get("event") or {}
            delta = parte.get("delta") or {}
            if delta.get("type") == "text_delta":
                ao_texto(delta.get("text") or "")
            elif parte.get("type") == "content_block_stop":
                ao_texto("\n\n")
        elif tipo == "result":
            certo = evento.get("subtype") == "success" and not evento.get("is_error")
            if certo:
                self._id = evento.get("session_id") or self._id
            return certo, evento.get("result") or "; ".join(map(str, evento.get("errors") or []))
        elif tipo == "system" and evento.get("subtype") == "init":
            self._id = evento.get("session_id") or self._id
        return None

    def _explicar(self, motivo):
        if "/login" in motivo:
            return "O Claude Code está sem login. Rode `claude` no terminal, entre na sua conta e tente de novo."
        return super()._explicar(motivo)
