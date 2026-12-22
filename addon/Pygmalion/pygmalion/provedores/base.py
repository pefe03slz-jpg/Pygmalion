"""Contrato comum dos provedores de IA."""
from dataclasses import dataclass, field


class ErroProvedor(Exception):
    """Falha com mensagem pronta para mostrar ao usuário."""


@dataclass
class Chamada:
    id: str
    nome: str
    args: dict


@dataclass
class Resultado:
    id: str
    texto: str
    erro: bool = False
    imagem: str | None = None  # PNG em base64


@dataclass
class Turno:
    chamadas: list = field(default_factory=list)  # vazia: a IA terminou
    custo: float = 0.0


class Provedor:
    """Guarda o histórico no formato da própria API."""

    def adicionar_usuario(self, texto):
        raise NotImplementedError

    def adicionar_resultados(self, resultados):
        raise NotImplementedError

    def retirar_ultima(self):
        """Tira a última mensagem do usuário, que ficou sem resposta."""
        raise NotImplementedError

    def proximo_turno(self, ao_texto, parar):
        """Devolve um Turno, ou None se o usuário parou."""
        raise NotImplementedError

    def cancelar(self):
        """Interrompe a resposta em andamento. Chamado de outra thread."""
