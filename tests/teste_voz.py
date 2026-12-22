"""Voz. Rode com o Python do FreeCAD: python tests/teste_voz.py"""
import hashlib
import io
import math
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "addon" / "Pygmalion"))

import FreeCAD  # noqa: F401  (disponibiliza o PySide)
from PySide import QtWidgets

from pygmalion import ditado, voz

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
SOM = b"".join(struct.pack("<h", int(9000 * math.sin(i / 8))) for i in range(voz.TAXA))


class Base(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(pasta.cleanup)
        m = mock.patch.dict(os.environ, PYGMALION_SESSAO=pasta.name)
        m.start()
        self.addCleanup(m.stop)


class Baixar(Base):
    def servir(self, estragar=False):
        pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(pasta.cleanup)
        pacote = io.BytesIO()
        with zipfile.ZipFile(pacote, "w") as z:
            for nome in ("Release/whisper-cli.exe", "Release/ggml-base.dll", "Release/outro.exe", "../fora.dll"):
                z.writestr(nome, nome)
        arquivos = {"w.zip": pacote.getvalue(), voz._MODELO: os.urandom(2_000_000)}
        for nome, dados in arquivos.items():
            (Path(pasta.name) / nome).write_bytes(dados)

        class T(SimpleHTTPRequestHandler):
            def __init__(self, *a):
                super().__init__(*a, directory=pasta.name)

            def log_message(self, *_):
                pass

        s = ThreadingHTTPServer(("127.0.0.1", 0), T)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        pacotes = tuple((n, f"http://127.0.0.1:{s.server_port}/{n}", len(d),
                         "0" * 64 if estragar and n == voz._MODELO else hashlib.sha256(d).hexdigest())
                        for n, d in arquivos.items())
        m = mock.patch.object(voz, "PACOTES", pacotes)
        m.start()
        self.addCleanup(m.stop)

    def nomes(self):
        return sorted(p.name for p in voz.pasta().iterdir())

    def test_baixa_e_confere(self):
        self.servir()
        partes = []
        self.assertFalse(voz.pronta())
        self.assertTrue(voz.baixar(partes.append, threading.Event()))
        self.assertTrue(voz.pronta())
        self.assertAlmostEqual(partes[-1], 1)
        self.assertEqual(self.nomes(), sorted(["ggml-base.dll", "whisper-cli.exe", voz._MODELO]))

    def test_arquivo_estranho_e_descartado(self):
        self.servir(estragar=True)
        with self.assertRaisesRegex(voz.ErroVoz, "diferente"):
            voz.baixar(lambda _: None, threading.Event())
        self.assertFalse(voz.pronta())

    def test_cancelar_e_sem_internet(self):
        self.servir()
        cancelar = threading.Event()
        cancelar.set()
        self.assertFalse(voz.baixar(lambda _: None, cancelar))
        self.assertEqual(self.nomes(), [])
        with mock.patch.object(voz, "PACOTES", (("a", "http://127.0.0.1:9/a", 1, ""),)):
            with self.assertRaisesRegex(voz.ErroVoz, "internet"):
                voz.baixar(lambda _: None, threading.Event())


class Transcrever(Base):
    def rodar(self, saida, amostras=SOM, codigo=0):
        voz.pasta().mkdir(parents=True, exist_ok=True)
        resposta = mock.Mock(returncode=codigo, stdout=saida)
        with mock.patch.object(voz.subprocess, "run", return_value=resposta) as chamada:
            try:
                return voz.transcrever(amostras)
            finally:
                self.chamou = chamada.called
                self.assertEqual(list(voz.pasta().glob("*.wav")), [])  # o áudio não fica guardado

    def test_textos(self):
        self.assertEqual(self.rodar(" Chapa de 80 x 50.\n Furo de 12 mm.\n"), "Chapa de 80 x 50. Furo de 12 mm.")
        self.assertEqual(self.rodar("[Música] Furo de 5 mm"), "Furo de 5 mm")
        for ruim in ("[BLANK_AUDIO]", "", " Legendas pela comunidade Amara.org"):
            with self.subTest(ruim), self.assertRaisesRegex(voz.ErroVoz, "Não entendi"):
                self.rodar(ruim)
        with self.assertRaisesRegex(voz.ErroVoz, "código 3"):
            self.rodar("", codigo=3)

    def test_silencio_nem_chega_a_ia(self):
        for som in (b"", bytes(voz.TAXA * 4), SOM[:2000]):
            with self.assertRaisesRegex(voz.ErroVoz, "Não ouvi"):
                self.rodar("inventado", som)
            self.assertFalse(self.chamou)


class GravadorFalso:
    nivel, erro, vivo = 0.1, None, True

    def iniciar(self):
        if self.erro:
            raise voz.ErroVoz(self.erro)
        GravadorFalso.aberto = True

    def gravando(self):
        return self.vivo

    def parar(self):
        GravadorFalso.aberto = False
        return SOM


class Botao(Base):
    def setUp(self):
        super().setUp()
        for m in (mock.patch.object(voz, "Gravador", GravadorFalso), mock.patch.object(voz, "pronta", lambda: True),
                  mock.patch.object(voz, "transcrever", lambda som: "furo de 20 mm")):
            m.start()
            self.addCleanup(m.stop)
        self.janela = QtWidgets.QWidget()
        self.campo = QtWidgets.QPlainTextEdit()
        self.d = ditado.Ditado(self.campo)
        coluna = QtWidgets.QVBoxLayout(self.janela)
        for w in (self.campo, self.d, self.d.botao):
            coluna.addWidget(w)
        self.janela.show()

    def ate(self, estado):
        fim = time.time() + 5
        while self.d.estado != estado:
            app.processEvents()
            time.sleep(0.005)
            self.assertLess(time.time(), fim)

    def test_fala_vira_texto_sem_enviar(self):
        self.campo.setPlainText("Aumenta o")
        self.d.alternar()
        self.assertEqual((self.d.estado, self.d.botao.text()), ("ouvindo", "Terminei"))
        self.assertTrue(self.d.botao.icon().isNull())
        self.d.alternar()
        self.assertFalse(GravadorFalso.aberto)
        self.assertEqual(self.d.botao.text(), "")
        self.assertFalse(self.d.botao.icon().isNull())
        self.ate("")
        self.assertEqual(self.campo.toPlainText(), "Aumenta o furo de 20 mm")

    def test_microfone_fecha_ao_esconder_ou_cancelar(self):
        for acao in (self.d.cancelar, self.janela.hide):
            self.janela.show()
            self.d.alternar()
            self.assertTrue(GravadorFalso.aberto)
            acao()
            self.assertFalse(GravadorFalso.aberto)
            self.assertEqual((self.d.estado, self.campo.toPlainText()), ("", ""))

    def test_tempo_maximo_e_sem_microfone(self):
        with mock.patch.object(GravadorFalso, "vivo", False):
            self.d.alternar()
            self.ate("")
        self.assertEqual(self.campo.toPlainText(), "furo de 20 mm")
        with mock.patch.object(GravadorFalso, "erro", "Não encontrei um microfone."):
            self.d.alternar()
        self.assertEqual(self.d.estado, "aviso")
        self.assertTrue(self.d.botao.isEnabled())

    def test_oferece_baixar(self):
        baixar = mock.Mock(return_value=True)
        with mock.patch.object(voz, "pronta", lambda: False), mock.patch.object(voz, "baixar", baixar):
            self.d.alternar()
            self.assertEqual(self.d.estado, "oferta")
            baixar.assert_not_called()
            self.d._baixar()
            self.ate("aviso")
        baixar.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
