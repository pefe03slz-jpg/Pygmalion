"""Fala para texto, sem mandar o áudio para fora: grava pelo Windows e transcreve com o whisper.cpp.

O programa e o modelo são baixados uma vez, a pedido do usuário, e conferidos por SHA-256.
"""
import array
import ctypes
import hashlib
import math
import os
import re
import subprocess
import threading
import time
import urllib.request
import uuid
import wave
import zipfile
from ctypes import wintypes

from .ponte import arquivo_sessao

TAXA = 16000
MAXIMO_S = 120
SILENCIO = 0.004  # abaixo disso, ninguém falou
_SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_MODELO = "ggml-small-q5_1.bin"
PACOTES = (  # (arquivo, endereço, tamanho, SHA-256), versões fixas
    ("whisper-bin-x64.zip",
     "https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip",
     9168428, "ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b"),
    (_MODELO,
     "https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/" + _MODELO,
     190085487, "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb"),
)
_USADOS = re.compile(r"(whisper-cli\.exe|whisper\.dll|ggml[\w-]*\.dll)")
_DICAS = ("Peça mecânica no FreeCAD. Chapa de 80 x 50 x 10 mm, furo de 12 mm no centro, filete, chanfro, rebaixo para "
          "parafuso Allen M6, flange, aba, círculo, diâmetro, espessura, STEP, STL.")
_NAO_E_FALA = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|legendas? (pela|por)[^.]*amara\.org\.?", re.I)
_baixando = threading.Lock()


class ErroVoz(Exception):
    """Falha com mensagem pronta para mostrar ao usuário."""


def disponivel():
    return os.name == "nt"


def pasta():
    return arquivo_sessao().parent / "voz"


def pronta():
    return (pasta() / "whisper-cli.exe").is_file() and (pasta() / _MODELO).is_file()


def tamanho_mb():
    return round(sum(p[2] for p in PACOTES) / 1e6)


def baixar(progresso, cancelar):
    """progresso(de 0 a 1). Devolve False se cancelado."""
    if not _baixando.acquire(blocking=False):
        raise ErroVoz("O download já está em andamento.")
    try:
        destino, total, feito = pasta(), sum(p[2] for p in PACOTES), 0
        destino.mkdir(parents=True, exist_ok=True)
        for nome, endereco, tamanho, soma in PACOTES:
            parte, conta = destino / f"{nome}.parte", hashlib.sha256()
            try:
                pedido = urllib.request.Request(endereco, headers={"User-Agent": "Pygmalion/0.1"})
                with urllib.request.urlopen(pedido, timeout=30) as origem, open(parte, "wb") as arquivo:
                    recebido = 0
                    while bloco := origem.read(1 << 18):
                        if cancelar.is_set():
                            return False
                        recebido += len(bloco)
                        if recebido > tamanho:
                            break
                        arquivo.write(bloco)
                        conta.update(bloco)
                        progresso((feito + recebido) / total)
                if conta.hexdigest() != soma:
                    raise ErroVoz("O arquivo baixado veio diferente do esperado, então foi descartado. Tente de novo.")
                if nome.endswith(".zip"):
                    _extrair(parte, destino)
                else:
                    os.replace(parte, destino / nome)
            finally:
                parte.unlink(missing_ok=True)
            feito += tamanho
        return True
    except OSError as erro:
        raise ErroVoz(f"Não consegui baixar. Confira a internet e o espaço em disco. ({erro})") from erro
    finally:
        _baixando.release()


def _extrair(pacote, destino):
    with zipfile.ZipFile(pacote) as arquivo:
        for item in arquivo.infolist():
            nome = item.filename.rsplit("/", 1)[-1]
            if _USADOS.fullmatch(nome):
                (destino / nome).write_bytes(arquivo.read(item))


def volume(amostras):
    """Média do som, de 0 a 1."""
    valores = array.array("h", amostras[:len(amostras) // 2 * 2])
    return math.sqrt(sum(v * v for v in valores) / len(valores)) / 32768 if valores else 0.0


def transcrever(amostras):
    """PCM de 16 bits, mono, 16 kHz -> texto."""
    segundos = len(amostras) / 2 / TAXA
    passo = TAXA // 5 * 2  # trechos de 0,2 s: uma palavra curta não some na média
    if segundos < 0.4 or max(volume(amostras[i:i + passo]) for i in range(0, len(amostras), passo)) < SILENCIO:
        raise ErroVoz("Não ouvi nada. Confira se o microfone está ligado e escolhido no Windows.")
    # Nomes relativos: o programa pode não aceitar acento no caminho do usuário.
    som = pasta() / f"fala-{uuid.uuid4().hex}.wav"
    try:
        with wave.open(str(som), "wb") as arquivo:
            arquivo.setnchannels(1)
            arquivo.setsampwidth(2)
            arquivo.setframerate(TAXA)
            arquivo.writeframes(amostras)
        args = [str(pasta() / "whisper-cli.exe"), "-m", _MODELO, "-l", "pt", "-nt", "-np", "-sns",
                "-t", str(max(2, min(8, (os.cpu_count() or 4) // 2))), "--prompt", _DICAS, "-f", som.name]
        saida = subprocess.run(args, cwd=str(pasta()), capture_output=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=60 + 3 * segundos, creationflags=_SEM_JANELA)
    except subprocess.TimeoutExpired:
        raise ErroVoz("A transcrição demorou demais. Tente uma fala mais curta.") from None
    except OSError as erro:
        raise ErroVoz(f"Não consegui transcrever: {erro}") from erro
    finally:
        som.unlink(missing_ok=True)
    if saida.returncode:
        raise ErroVoz(f"O programa de voz falhou (código {saida.returncode}).")
    texto = " ".join(_NAO_E_FALA.sub(" ", saida.stdout).split()).replace("chamfr", "chanfr")
    if not re.search(r"\w", texto):
        raise ErroVoz("Não entendi a fala. Tente de novo, mais perto do microfone.")
    return texto


class _Formato(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tipo", wintypes.WORD), ("canais", wintypes.WORD), ("taxa", wintypes.DWORD),
                ("bytes_s", wintypes.DWORD), ("bloco", wintypes.WORD), ("bits", wintypes.WORD), ("extra", wintypes.WORD)]


class _Trecho(ctypes.Structure):
    _fields_ = [("dados", ctypes.c_void_p), ("tamanho", wintypes.DWORD), ("gravado", wintypes.DWORD),
                ("usuario", ctypes.c_size_t), ("situacao", wintypes.DWORD), ("voltas", wintypes.DWORD),
                ("proximo", ctypes.c_void_p), ("reservado", ctypes.c_size_t)]


class Gravador:
    """Grava do microfone padrão do Windows até parar()."""

    def __init__(self):
        self.nivel = 0.0
        self._pedacos = []
        self._parar = threading.Event()
        self._linha = None

    def iniciar(self):
        winmm = ctypes.WinDLL("winmm")
        for nome in ("waveInPrepareHeader", "waveInAddBuffer", "waveInUnprepareHeader"):
            getattr(winmm, nome).argtypes = [ctypes.c_void_p, ctypes.POINTER(_Trecho), wintypes.UINT]
        for nome in ("waveInStart", "waveInReset", "waveInClose"):
            getattr(winmm, nome).argtypes = [ctypes.c_void_p]
        winmm.waveInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.UINT, ctypes.POINTER(_Formato),
                                     ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
        if not winmm.waveInGetNumDevs():
            raise ErroVoz("Não encontrei um microfone.")
        aparelho, formato = ctypes.c_void_p(), _Formato(1, 1, TAXA, TAXA * 2, 2, 16, 0)
        if winmm.waveInOpen(ctypes.byref(aparelho), 0xFFFFFFFF, ctypes.byref(formato), 0, 0, 0):
            raise ErroVoz("O Windows não liberou o microfone. Veja em Configurações > Privacidade > Microfone.")
        tamanho = TAXA // 10 * 2  # 0,1 s
        memorias = [ctypes.create_string_buffer(tamanho) for _ in range(8)]
        trechos = [_Trecho(dados=ctypes.addressof(m), tamanho=tamanho) for m in memorias]
        medida = ctypes.sizeof(_Trecho)
        for t in trechos:
            winmm.waveInPrepareHeader(aparelho, ctypes.byref(t), medida)
            winmm.waveInAddBuffer(aparelho, ctypes.byref(t), medida)

        def recolher(i):
            pedaco = memorias[i].raw[:trechos[i].gravado]
            if pedaco:
                self._pedacos.append(pedaco)
                self.nivel = volume(pedaco)

        def rodar():
            fim, i = time.monotonic() + MAXIMO_S, 0
            while not self._parar.is_set() and time.monotonic() < fim:
                if trechos[i].situacao & 1:  # cheio; os trechos voltam na ordem
                    recolher(i)
                    winmm.waveInAddBuffer(aparelho, ctypes.byref(trechos[i]), medida)
                    i = (i + 1) % len(trechos)
                else:
                    time.sleep(0.02)
            winmm.waveInReset(aparelho)
            for k in range(len(trechos)):
                recolher((i + k) % len(trechos))
            for t in trechos:
                winmm.waveInUnprepareHeader(aparelho, ctypes.byref(t), medida)
            winmm.waveInClose(aparelho)

        if winmm.waveInStart(aparelho):
            self._parar.set()
            rodar()
            raise ErroVoz("O microfone não começou a gravar.")
        self._linha = threading.Thread(target=rodar, daemon=True)
        self._linha.start()

    def gravando(self):
        return self._linha is not None and self._linha.is_alive()

    def parar(self):
        """Solta o microfone e devolve o que foi gravado."""
        self._parar.set()
        if self._linha is not None:
            self._linha.join(3)
        return b"".join(self._pedacos)
