"""Claude, pela biblioteca oficial da Anthropic."""
import sys

from .. import config
from ..esquemas import ESQUEMAS
from ..instrucoes import INSTRUCOES
from .base import Chamada, ErroProvedor, Provedor, Turno
from .modelos import MODELOS


def _sdk():
    pasta = str(config.PASTA_VENDOR)
    if pasta not in sys.path:
        sys.path.append(pasta)
    try:
        import anthropic
    except ImportError as erro:
        raise ErroProvedor(
            "Falta a biblioteca do Claude. Rode scripts/instalar.ps1 e reabra o FreeCAD.") from erro
    return anthropic


class ClaudeProvedor(Provedor):
    def __init__(self, chave, modelo="claude-opus-5-6", endereco=None):
        if not chave:
            raise ErroProvedor("Falta a chave da API do Claude. Abra Ajustes.")
        self._anthropic = _sdk()
        opcoes = {"base_url": endereco} if endereco else {}
        self._cliente = self._anthropic.Anthropic(api_key=chave, **opcoes)
        self.modelo = modelo
        self._mensagens = []
        self._fluxo = None

    def adicionar_usuario(self, texto):
        self._mensagens.append({"role": "user", "content": texto})

    def retirar_ultima(self):
        if self._mensagens and self._mensagens[-1]["role"] == "user":
            self._mensagens.pop()

    def adicionar_resultados(self, resultados):
        blocos = []
        for r in resultados:
            conteudo = [{"type": "text", "text": r.texto}]
            if r.imagem:
                conteudo.append({
                    "type": "image",
                    "source": {"type": "base64", "media_type": "image/png", "data": r.imagem}})
            blocos.append({
                "type": "tool_result", "tool_use_id": r.id, "content": conteudo, "is_error": r.erro})
        self._mensagens.append({"role": "user", "content": blocos})

    def cancelar(self):
        fluxo = self._fluxo
        if fluxo is not None:
            try:
                fluxo.close()
            except Exception:
                pass  # a thread da conversa trata a conexão encerrada

    def _parametros(self):
        pedido = {
            "model": self.modelo,
            "max_tokens": 32000,
            "system": INSTRUCOES,
            "tools": [{**e, "strict": True} for e in ESQUEMAS],
            "messages": self._mensagens,
            "cache_control": {"type": "ephemeral"},
            "output_config": {"effort": "medium"},
        }
        if self.modelo != "claude-haiku-5-5":
            # "updates" traz os recados curtos entre as etapas, sem o raciocínio.
            pedido["thinking"] = {"type": "adaptive", "display": "updates"}
            # Se os filtros recusarem por engano, outro modelo responde.
            pedido["fallbacks"] = "default"
            pedido["betas"] = ["thinking-display-updates-2026-08-18", "server-side-fallback-2026-07-01"]
        return pedido

    def proximo_turno(self, ao_texto, parar):
        api = self._anthropic
        try:
            with self._cliente.beta.messages.stream(**self._parametros()) as fluxo:
                self._fluxo = fluxo
                for evento in fluxo:
                    if parar.is_set():
                        return None
                    if evento.type == "text":
                        ao_texto(evento.text)
                    elif evento.type == "thinking" and evento.thinking:
                        ao_texto(evento.thinking)
                    elif evento.type == "content_block_stop":
                        ao_texto("\n\n")
                mensagem = fluxo.get_final_message()
        except Exception as erro:
            if parar.is_set():
                return None
            raise ErroProvedor(self._explicar(api, erro)) from erro
        finally:
            self._fluxo = None

        if parar.is_set():
            return None
        fim = mensagem.stop_reason
        if fim == "refusal":
            raise ErroProvedor("O Claude recusou este pedido. Tente descrever a peça de outro jeito.")
        if fim == "max_tokens":
            raise ErroProvedor("A resposta ficou longa demais e foi cortada. Divida o pedido em partes.")
        if fim not in ("end_turn", "stop_sequence", "tool_use"):
            raise ErroProvedor(f"O Claude parou antes de terminar ({fim}). Tente de novo.")
        self._mensagens.append({"role": "assistant", "content": mensagem.content})
        chamadas = [Chamada(b.id, b.name, b.input) for b in mensagem.content if b.type == "tool_use"]
        return Turno(chamadas if fim == "tool_use" else [], self._custo(mensagem.usage))

    def _custo(self, uso):
        m = MODELOS[self.modelo]
        return (
            uso.input_tokens * m.entrada
            + (uso.cache_creation_input_tokens or 0) * m.entrada * 1.25
            + (uso.cache_read_input_tokens or 0) * m.cache
            + uso.output_tokens * m.saida) / 1_000_000

    @staticmethod
    def _explicar(api, erro):
        if isinstance(erro, api.AuthenticationError):
            return "A chave da API não foi aceita. Confira em Ajustes."
        if isinstance(erro, api.PermissionDeniedError):
            return "Esta chave não tem permissão para usar o modelo escolhido."
        if isinstance(erro, api.NotFoundError):
            return "O modelo escolhido não está disponível para esta chave."
        if isinstance(erro, api.RateLimitError):
            return "Muitos pedidos em pouco tempo. Espere um minuto e tente de novo."
        if isinstance(erro, api.APIStatusError):
            if "credit balance" in str(erro).lower():
                return "A conta da API está sem créditos. Adicione no Console da Anthropic."
            if erro.status_code >= 500:
                return "O serviço do Claude está instável agora. Tente de novo em instantes."
            return f"O Claude recusou a chamada (erro {erro.status_code}): {erro.message}"
        if isinstance(erro, api.APIConnectionError):
            return "Sem conexão com o Claude. Confira a internet."
        return f"Falha inesperada na conversa com o Claude: {erro}"
