"""Modelos do OpenCode Zen que falam o formato chat/completions."""
import json
import uuid

import requests

from ..esquemas import ESQUEMAS
from ..instrucoes import INSTRUCOES
from .base import Chamada, ErroProvedor, Provedor, Turno
from .modelos import MODELOS

ENDERECO = "https://opencode.ai/inference/openai/v1"


class OpenCodeProvedor(Provedor):
    def __init__(self, chave, modelo, endereco=ENDERECO):
        if not chave:
            raise ErroProvedor("Falta a chave do OpenCode. Abra Ajustes.")
        self.modelo = modelo
        self._url = endereco + "/chat/completions"
        self._cabecalhos = {
            "Authorization": f"Bearer {chave}",
            "User-Agent": "Pygmalion/0.1",
            "x-opencode-session": str(uuid.uuid4()),
        }
        self._mensagens = [{"role": "system", "content": INSTRUCOES}]
        self._resposta = None

    def adicionar_usuario(self, texto):
        self._mensagens.append({"role": "user", "content": texto})

    def retirar_ultima(self):
        if self._mensagens[-1]["role"] == "user":
            self._mensagens.pop()

    def adicionar_resultados(self, resultados):
        for r in resultados:
            texto = f"ERRO: {r.texto}" if r.erro else r.texto
            self._mensagens.append({"role": "tool", "tool_call_id": r.id, "content": texto})
        imagens = [r.imagem for r in resultados if r.imagem]
        if imagens and MODELOS[self.modelo].ve_imagem:
            self._mensagens.append({"role": "user", "content": [
                {"type": "text", "text": "Imagem da peça, tirada por verificar_modelo."},
                *({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{i}"}} for i in imagens)]})

    def cancelar(self):
        if self._resposta is not None:
            self._resposta.close()

    def proximo_turno(self, ao_texto, parar):
        pedido = {
            "model": self.modelo,
            "messages": self._mensagens,
            "tools": [{"type": "function", "function": {
                "name": e["name"], "description": e["description"], "parameters": e["input_schema"]}}
                for e in ESQUEMAS],
            "max_tokens": 16000,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        texto, raciocinio, chamadas, fim, uso = "", "", {}, None, {}
        try:
            with requests.post(
                    self._url, json=pedido, headers=self._cabecalhos, stream=True, timeout=(10, 180)) as resposta:
                self._resposta = resposta
                if resposta.status_code != 200:
                    raise ErroProvedor(self._explicar(resposta))
                for linha in resposta.iter_lines(chunk_size=None):
                    if parar.is_set():
                        return None
                    if not linha.startswith(b"data:"):
                        continue
                    dados = linha[5:].strip()
                    if dados == b"[DONE]":
                        break
                    parte = json.loads(dados)
                    if parte.get("error"):
                        raise ErroProvedor(f"O OpenCode falhou: {self._mensagem(parte)}")
                    uso = parte.get("usage") or uso
                    for escolha in parte.get("choices") or []:
                        delta = escolha.get("delta") or {}
                        if delta.get("content"):
                            texto += delta["content"]
                            ao_texto(delta["content"])
                        raciocinio += delta.get("reasoning_content") or ""
                        for c in delta.get("tool_calls") or []:
                            atual = chamadas.setdefault(c.get("index", 0), {"id": "", "nome": "", "args": ""})
                            funcao = c.get("function") or {}
                            atual["id"] = c.get("id") or atual["id"]
                            atual["nome"] = funcao.get("name") or atual["nome"]
                            atual["args"] += funcao.get("arguments") or ""
                        fim = escolha.get("finish_reason") or fim
        except ErroProvedor:
            raise
        except Exception as erro:
            if parar.is_set():
                return None
            if isinstance(erro, (requests.ConnectionError, requests.Timeout)):
                raise ErroProvedor("A conexão com o OpenCode falhou. Confira a internet e tente de novo.") from erro
            raise ErroProvedor(f"Resposta inesperada do OpenCode: {erro}") from erro
        finally:
            self._resposta = None

        if fim == "length":
            raise ErroProvedor("A resposta ficou longa demais e foi cortada. Divida o pedido em partes.")
        if fim not in ("stop", "tool_calls"):
            raise ErroProvedor("O modelo parou antes de terminar. Tente de novo ou troque de modelo.")
        ao_texto("\n\n")
        prontas = []
        for c in chamadas.values():
            try:
                args = json.loads(c["args"] or "{}")
            except ValueError:
                args = None
            # Sem argumentos válidos, a ferramenta recusa e o modelo refaz.
            prontas.append(Chamada(c["id"] or f"call_{uuid.uuid4().hex}", c["nome"], args if isinstance(args, dict) else {}))
        mensagem = {"role": "assistant", "content": texto}
        if raciocinio:
            mensagem["reasoning_content"] = raciocinio
        if prontas:
            mensagem["tool_calls"] = [{"id": c.id, "type": "function", "function": {
                "name": c.nome, "arguments": json.dumps(c.args, ensure_ascii=False)}} for c in prontas]
        self._mensagens.append(mensagem)
        return Turno(prontas, self._custo(uso))

    def _custo(self, uso):
        m = MODELOS[self.modelo]
        total = uso.get("prompt_tokens") or 0
        cache = (uso.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        return ((total - cache) * m.entrada + cache * m.cache + (uso.get("completion_tokens") or 0) * m.saida) / 1e6

    @staticmethod
    def _mensagem(corpo):
        erro = corpo.get("error") if isinstance(corpo, dict) else None
        return str(erro.get("message") if isinstance(erro, dict) else erro)[:300]

    def _explicar(self, resposta):
        codigo = resposta.status_code
        try:
            detalhe = self._mensagem(resposta.json())
        except ValueError:
            detalhe = ""
        if codigo == 401:
            return "A chave do OpenCode não foi aceita. Confira em Ajustes."
        if codigo == 402 or "balance" in detalhe.lower() or "credit" in detalhe.lower():
            return "A conta do OpenCode está sem créditos."
        if codigo == 429:
            return "Muitos pedidos em pouco tempo. Espere um minuto e tente de novo."
        if codigo >= 500:
            return "O OpenCode está instável agora. Tente de novo em instantes."
        return f"O OpenCode recusou a chamada (erro {codigo}): {detalhe}"
