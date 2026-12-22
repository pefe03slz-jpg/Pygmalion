"""Servidor local que imita a API do Claude em streaming, para testar sem chave nem custo."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def fala(texto):
    return ({"type": "text", "text": ""}, [{"type": "text_delta", "text": p + " "} for p in texto.split(" ")])


def uso(nome, args, _n=[0]):
    _n[0] += 1
    return ({"type": "tool_use", "id": f"toolu_{_n[0]}", "name": nome, "input": {}},
            [{"type": "input_json_delta", "partial_json": json.dumps(args)}])


class ApiFalsa:
    """roteiro: lista de (stop_reason, blocos) ou de código HTTP de erro."""

    def __init__(self, roteiro, atraso=0.0):
        self.pedidos, self.cabecalhos = [], []
        roteiro = list(roteiro)
        api = self

        class Tratador(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                api.pedidos.append(corpo)
                api.cabecalhos.append(dict(self.headers))
                passo = roteiro.pop(0)
                if isinstance(passo, int):
                    dados = json.dumps({"type": "error", "error": {"type": "erro", "message": "falhou"}}).encode()
                    self.send_response(passo)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(dados)))
                    self.end_headers()
                    self.wfile.write(dados)
                    return
                fim, blocos = passo
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    self.evento("message_start", message={
                        "id": "msg_1", "type": "message", "role": "assistant", "model": corpo["model"],
                        "content": [], "stop_reason": None, "stop_sequence": None,
                        "usage": {"input_tokens": 2000, "output_tokens": 1}})
                    for i, (bloco, deltas) in enumerate(blocos):
                        self.evento("content_block_start", index=i, content_block=bloco)
                        for delta in deltas:
                            time.sleep(atraso)
                            self.evento("content_block_delta", index=i, delta=delta)
                        self.evento("content_block_stop", index=i)
                    self.evento("message_delta", delta={"stop_reason": fim, "stop_sequence": None},
                                usage={"output_tokens": 300})
                    self.evento("message_stop")
                except OSError:
                    pass  # o painel cancelou

            def evento(self, tipo, **dados):
                self.wfile.write(f"event: {tipo}\ndata: {json.dumps({'type': tipo, **dados})}\n\n".encode())
                self.wfile.flush()

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), Tratador)
        self.servidor.daemon_threads = True
        self.endereco = f"http://127.0.0.1:{self.servidor.server_port}"
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()

    def fechar(self):
        self.servidor.shutdown()
        self.servidor.server_close()


def par(nome, valor, descricao):
    return {"nome": nome, "valor": valor, "unidade": "mm", "descricao": descricao}


ROTEIRO_CHAPA = [
    ("tool_use", [fala("Vou montar a chapa com as medidas numa planilha."),
                  uso("nova_peca", {"nome": "Chapa com furo"}),
                  uso("definir_parametros", {"parametros": [
                      par("comprimento", "80", "Comprimento em X"), par("largura", "50", "Largura em Y"),
                      par("espessura", "10", "Espessura em Z"), par("diametro_furo", "12", "Furo central")]})]),
    ("tool_use", [uso("criar_esboco", {
        "nome": "Contorno", "plano": "XY", "deslocamento": "0", "retangulos": [
            {"centro_x": "0", "centro_y": "0", "largura": "comprimento", "altura": "largura"}]})]),
    ("tool_use", [uso("extrudar", {
        "nome": "Chapa", "esboco": "Contorno", "comprimento": "espessura", "sentido": "normal"})]),
    ("tool_use", [uso("furar", {
        "nome": "Furo central", "plano": "XY", "deslocamento": "0", "centros": [{"x": "0", "y": "0"}],
        "diametro": "diametro_furo", "passante": True})]),
    ("tool_use", [uso("verificar_modelo", {})]),
    ("end_turn", [fala("Pronto: chapa de **80 x 50 x 10 mm** com furo passante de **12 mm** no centro. "
                       "Para mudar, edite a planilha *Parametros* ou me peça aqui.")]),
]

PLANO_CHAPA = {
    "nome": "Chapa com furo", "resumo": "Uma chapa com um furo passante no centro.",
    "medidas": [
        {"nome": "Comprimento", "valor": "80 mm", "origem": "pedida"},
        {"nome": "Largura", "valor": "50 mm", "origem": "pedida"},
        {"nome": "Espessura", "valor": "10 mm", "origem": "escolhida"},
        {"nome": "Diâmetro do furo", "valor": "12 mm", "origem": "pedida"}],
    "etapas": ["Medidas na planilha", "Contorno da chapa", "Volume da chapa", "Furo no centro"]}
PERGUNTAS = {"perguntas": [
    {"pergunta": "Qual a distância dos furos até a borda?", "sugestao": "10 mm"},
    {"pergunta": "Qual parafuso vai passar nos furos?", "sugestao": "M6, furo de 6,6 mm"}]}
ROTEIRO_COM_PLANO = [("tool_use", [uso("propor_plano", PLANO_CHAPA)]), *ROTEIRO_CHAPA]
