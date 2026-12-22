"""Modelos oferecidos no modo API. Preços em US$ por milhão de tokens."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Modelo:
    nome: str
    provedor: str
    entrada: float
    saida: float
    cache: float
    ve_imagem: bool = True


MODELOS = {
    "claude-opus-5-6": Modelo("Claude Opus 5.6", "claude", 4.00, 20.00, 0.20),
    "claude-sonnet-5-6": Modelo("Claude Sonnet 5.6", "claude", 2.00, 10.00, 0.10),
    "claude-haiku-5-5": Modelo("Claude Haiku 5.5", "claude", 0.10, 0.50, 0.01),
    # Lista e preços: https://opencode.ai/inference/v1/models
    "kimi-k3.1-pro": Modelo("OpenCode: Kimi K3.1 Pro", "opencode", 2.00, 10.00, 0.20),
    "qwen3.8-max": Modelo("OpenCode: Qwen3.8 Max", "opencode", 2.00, 6.00, 0.25),
    "glm-5.3": Modelo("OpenCode: GLM 5.3", "opencode", 0.56, 1.76, 0.104, ve_imagem=False),
    "deepseek-v4.1-flash": Modelo("OpenCode: DeepSeek V4.1 Flash", "opencode", 0.12, 0.48, 0.0024),
}
MODELO_PADRAO = "claude-opus-5-6"
