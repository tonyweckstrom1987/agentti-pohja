"""llm.http_post ei seuraa uudelleenohjauksia (3xx on virhe) eika valita Authorization-otsaketta toiselle isannalle.
Testipalvelimet ovat paikallisia (127.0.0.1, satunnainen portti); mitaan ulkoverkkoon ei kutsuta.
Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import sys as _sys, pathlib as _pl  # tuontipolku: CI ajaa repon juuresta, tuotanto paivakatsaus/-hakemistosta
_sys.path[:0] = [str(_pl.Path(__file__).resolve().parent.parent), str(_pl.Path(__file__).resolve().parent)]
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import llm  # noqa: E402

AVAIN = "TESTIAVAIN-EI-OIKEA-555"
VASTAUS = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}


class Palvelin:
    """Pieni paikallinen HTTP-palvelin: tallentaa pyynnot ja vastaa annetulla koodilla/otsakkeilla."""
    def __init__(self, koodi=200, sijainti=None, runko=None):
        self.pyynnot = []
        palvelin = self

        class Kasittelija(http.server.BaseHTTPRequestHandler):
            def _kasittele(self):
                pituus = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(pituus)
                palvelin.pyynnot.append({"metodi": self.command, "polku": self.path, "otsakkeet": {k.lower(): v for k, v in self.headers.items()}})
                self.send_response(koodi)
                if sijainti:
                    self.send_header("Location", sijainti() if callable(sijainti) else sijainti)
                data = json.dumps(runko if runko is not None else VASTAUS).encode()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_POST = do_GET = _kasittele

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Kasittelija)
        self.portti = self.httpd.server_address[1]
        self.saie = threading.Thread(target=lambda: self.httpd.serve_forever(poll_interval=0.02), daemon=True)
        self.saie.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.portti}"

    def sulje(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class UudelleenohjausTesti(unittest.TestCase):
    def setUp(self):
        self.palvelimet = []

    def tearDown(self):
        for p in self.palvelimet:
            p.sulje()

    def uusi(self, **kw):
        p = Palvelin(**kw)
        self.palvelimet.append(p)
        return p

    def pari(self, koodi):
        """A vastaa uudelleenohjauksella B:hen; B tallentaa kaiken, mita sille tulee."""
        b = self.uusi()
        a = self.uusi(koodi=koodi, sijainti=lambda: f"{b.url}/varastettu")
        return a, b

    def test_302_on_virhe_eika_toinen_isanta_saa_pyyntoa_tai_avainta(self):
        a, b = self.pari(302)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            llm.http_post(f"{a.url}/v1/chat/completions", AVAIN, {"x": 1})
        self.assertEqual(ctx.exception.code, 302)
        self.assertEqual(len(a.pyynnot), 1)
        self.assertEqual(a.pyynnot[0]["otsakkeet"]["authorization"], f"Bearer {AVAIN}")      # alkuperaiselle isannalle avain kuuluu
        self.assertEqual(b.pyynnot, [])                                                          # toinen isanta ei saa mitaan

    def test_kaikki_3xx_koodit_ovat_virheita(self):
        for koodi in (301, 302, 303, 307, 308):
            with self.subTest(koodi=koodi):
                a, b = self.pari(koodi)
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    llm.http_post(f"{a.url}/v1/chat/completions", AVAIN, {"x": 1})
                self.assertEqual(ctx.exception.code, koodi)
                self.assertEqual(b.pyynnot, [], msg=koodi)

    def test_uudelleenohjaus_samalle_isannalle_ei_seurata_myoskaan(self):
        a = self.uusi(koodi=302, sijainti="/toinen-polku")
        with self.assertRaises(urllib.error.HTTPError):
            llm.http_post(f"{a.url}/v1/chat/completions", AVAIN, {"x": 1})
        self.assertEqual([p["polku"] for p in a.pyynnot], ["/v1/chat/completions"])

    def test_normaali_vastaus_toimii_ja_otsakkeet_oikein(self):
        a = self.uusi()
        tulos = llm.http_post(f"{a.url}/v1/chat/completions", AVAIN, {"model": "m"})
        self.assertEqual(tulos, VASTAUS)
        p = a.pyynnot[0]
        self.assertEqual((p["metodi"], p["polku"]), ("POST", "/v1/chat/completions"))
        self.assertEqual(p["otsakkeet"]["authorization"], f"Bearer {AVAIN}")
        self.assertEqual(p["otsakkeet"]["content-type"], "application/json")

    def test_ymparistoproxya_ei_kayteta(self):
        """HTTP_PROXY/http_proxy ei saa ohjata avainta valipalvelimelle."""
        proxy = self.uusi()
        a = self.uusi()
        env = {"http_proxy": proxy.url, "HTTP_PROXY": proxy.url, "no_proxy": "", "NO_PROXY": ""}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(llm.http_post(f"{a.url}/v1/x", AVAIN, {}), VASTAUS)
        self.assertEqual(proxy.pyynnot, [])
        self.assertEqual(len(a.pyynnot), 1)

    def test_kysy_kayttaa_samaa_polkua_302_on_llmvirhe_ja_kirjataan_kuluihin(self):
        a, b = self.pari(302)
        tmp = tempfile.TemporaryDirectory()
        try:
            kulu = Path(tmp.name) / "kulu.json"
            asetukset = config.Asetukset(telegram_token="1:T", telegram_chat_id="42", profiili_polku=Path("/x"),
                                         llm_base_url=f"{a.url}/v1", llm_api_key=AVAIN)
            with self.assertRaises(llm.LlmVirhe) as ctx:
                llm.kysy("p", ["<data>\nx\n</data>"], asetukset=asetukset, kulu_polku=kulu,
                         nyt=datetime(2026, 10, 14, 5, tzinfo=timezone.utc))
            self.assertIn("HTTP 302", str(ctx.exception))
            self.assertNotIn(AVAIN, str(ctx.exception))
            self.assertEqual(b.pyynnot, [])
            k = json.loads(kulu.read_text(encoding="utf-8"))
            self.assertEqual((k["paiva_kutsut"], k["paiva_epaonnistuneet"]), (1, 1))
        finally:
            tmp.cleanup()

    def test_lahdekoodissa_ei_oletusavaajaa_authorization_otsakkeella(self):
        lahde = (Path(__file__).resolve().parent.parent / "llm.py").read_text(encoding="utf-8")
        self.assertNotIn("urllib.request.urlopen(", lahde)                                     # oletusavaaja seuraisi uudelleenohjauksia
        self.assertIn("ProxyHandler({})", lahde)


if __name__ == "__main__":
    unittest.main()
