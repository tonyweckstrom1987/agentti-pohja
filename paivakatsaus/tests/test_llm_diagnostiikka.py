"""Tarkat llm-virhekoodit lokissa (llm_aikakatkaisu, llm_http_<koodi>, llm_yhteys, llm_vastaus_tyhja, llm_vastaus_katkaistu,
llm_vastaus_ei_json, llm_skeema). Oikea llm.http_post paikallista feikkipalvelinta (127.0.0.1) vasten; ei ulkoverkkoa.
Lokiin saa tulla vain koodi, HTTP-status, finish_reason, tokenit ja kestosekunnit - ei vastausta, avainta eika URLia."""
import sys as _sys, pathlib as _pl  # tuontipolku: CI ajaa repon juuresta, tuotanto paivakatsaus/-hakemistosta
_sys.path[:0] = [str(_pl.Path(__file__).resolve().parent.parent), str(_pl.Path(__file__).resolve().parent)]
import http.server
import json
import re
import threading
import unittest
from unittest import mock

from ymparisto import Ymparisto, LLM_AVAIN, HYVA, llm_vastaus
import llm

SALAINEN_VASTAUS = "MALLIN-VASTAUS-EI-LOKIIN-4711"


class Feikki:
    def __init__(self, viive=0.0, status=200, runko=None, raaka=None):
        f = self
        f.pyynnot = 0

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                f.pyynnot += 1
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if viive:
                    threading.Event().wait(viive)               # time.sleep on mockattu Ymparistossa
                data = raaka if raaka is not None else json.dumps(runko).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        class S(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *a):
                pass

        self.httpd = S(("127.0.0.1", 0), H)
        self.portti = self.httpd.server_address[1]
        threading.Thread(target=lambda: self.httpd.serve_forever(poll_interval=0.02), daemon=True).start()

    def sulje(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Pohja(Ymparisto, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.normaali_data()
        self.palvelimet = []
        p = mock.patch.object(llm, "AIKAKATKAISU", 0.4)          # vain testissa lyhyt; tuotantoarvoon (120 s) ei kosketa
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        for f in self.palvelimet:
            f.sulje()
        super().tearDown()

    def feikki(self, **kw):
        f = Feikki(**kw)
        self.palvelimet.append(f)
        self.env["LLM_BASE_URL"] = f"http://127.0.0.1:{f.portti}/v1"
        return f

    def aja(self):
        koodi = run_ajo(self)
        return koodi, self.loki_teksti()

    def tarkista(self, odotettu, loki):
        rivi = loki.strip().splitlines()[-1]
        self.assertRegex(rivi, rf"virhekoodi={re.escape(odotettu)}(\s|$)")
        for kielletty in (LLM_AVAIN, SALAINEN_VASTAUS, "127.0.0.1", "/v1", "chat/completions"):
            self.assertNotIn(kielletty, loki)
            self.assertNotIn(kielletty, self.err)
        self.assertRegex(rivi, r"kesto_s=\d+\.\d{2}")
        return rivi


def run_ajo(t):
    import run
    import io
    ulos, err = io.StringIO(), io.StringIO()
    koodi = run.ajo(kayta_llm=True, laheta=False, polut=t.polut, http_llm=None, http_send=None, tuloste=ulos, virhetuloste=err,
                    viive=0, env=t.env, nyt=__import__("ymparisto").NYT)
    t.ulos, t.err = ulos.getvalue(), err.getvalue()
    return koodi


class KooditTesti(Pohja):
    def test_aikakatkaisu(self):
        self.feikki(viive=1.5, runko=llm_vastaus())
        koodi, loki = self.aja()
        self.assertEqual(koodi, 1)
        rivi = self.tarkista("llm_aikakatkaisu", loki)
        kesto = float(re.search(r"kesto_s=(\d+\.\d+)", rivi).group(1))
        self.assertTrue(0.3 <= kesto < 1.4, kesto)

    def test_http_500(self):
        self.feikki(status=500, runko={"error": SALAINEN_VASTAUS})
        koodi, loki = self.aja()
        self.assertEqual(koodi, 1)
        rivi = self.tarkista("llm_http_500", loki)
        self.assertIn("http=500", rivi)

    def test_http_429(self):
        self.feikki(status=429, runko={"error": SALAINEN_VASTAUS})
        self.assertEqual(self.aja()[0], 1)
        self.tarkista("llm_http_429", self.loki_teksti())

    def test_yhteys(self):
        f = self.feikki(runko=llm_vastaus())
        f.sulje()                                               # portti kiinni -> yhteys evataan
        self.palvelimet.remove(f)
        koodi, loki = self.aja()
        self.assertEqual(koodi, 1)
        self.tarkista("llm_yhteys", loki)

    def test_vastaus_tyhja(self):
        self.feikki(runko=llm_vastaus("", prompt=900, completion=0))
        koodi, loki = self.aja()
        self.assertEqual(koodi, 1)
        rivi = self.tarkista("llm_vastaus_tyhja", loki)
        self.assertIn("tokenit=900/0", rivi)
        self.assertIn("finish=stop", rivi)

    def test_vastaus_tyhja_content_null(self):
        self.feikki(runko={"choices": [{"message": {"content": None}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 0}})
        self.assertEqual(self.aja()[0], 1)
        self.tarkista("llm_vastaus_tyhja", self.loki_teksti())

    def test_vastaus_katkaistu(self):
        self.feikki(runko=llm_vastaus(SALAINEN_VASTAUS + ' {"top3": [', finish="length", prompt=1200, completion=800))
        koodi, loki = self.aja()
        self.assertEqual(koodi, 1)
        rivi = self.tarkista("llm_vastaus_katkaistu", loki)
        self.assertIn("finish=length", rivi)
        self.assertIn("tokenit=1200/800", rivi)

    def test_katkaistu_tyhjalla_contentilla_on_katkaistu(self):
        self.feikki(runko=llm_vastaus("", finish="length", prompt=1200, completion=800))        # esim. ajattelu synti koko max_tokensin
        self.assertEqual(self.aja()[0], 1)
        self.tarkista("llm_vastaus_katkaistu", self.loki_teksti())

    def test_vastaus_ei_json_sisalto(self):
        self.feikki(runko=llm_vastaus(SALAINEN_VASTAUS + " ei ole jsonia"))
        self.assertEqual(self.aja()[0], 1)
        self.tarkista("llm_vastaus_ei_json", self.loki_teksti())

    def test_vastaus_ei_json_http_runko(self):
        self.feikki(raaka=("<html>" + SALAINEN_VASTAUS + "</html>").encode())
        self.assertEqual(self.aja()[0], 1)
        self.tarkista("llm_vastaus_ei_json", self.loki_teksti())

    def test_skeema_vaara_rakenne(self):
        self.feikki(runko=llm_vastaus({"top3": [{"asia": SALAINEN_VASTAUS, "miksi": "x"}], "uutta": [], "ehdotukset": []}))
        self.assertEqual(self.aja()[0], 1)
        self.tarkista("llm_skeema", self.loki_teksti())

    def test_skeema_vaarat_avaimet(self):
        self.feikki(runko=llm_vastaus({"foo": SALAINEN_VASTAUS}))
        self.assertEqual(self.aja()[0], 1)
        self.tarkista("llm_skeema", self.loki_teksti())

    def test_skeema_puuttuva_choices(self):
        self.feikki(runko={"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 1}})
        self.assertEqual(self.aja()[0], 1)
        self.tarkista("llm_skeema", self.loki_teksti())

    def test_onnistunut_ajo_kirjaa_keston_ilman_virhekoodia(self):
        self.feikki(runko=llm_vastaus(HYVA))
        koodi, loki = self.aja()
        self.assertEqual(koodi, 0)
        rivi = loki.strip().splitlines()[-1]
        self.assertIn("virhekoodi=-", rivi)
        self.assertRegex(rivi, r"kesto_s=\d+\.\d{2}")
        self.assertIn("finish=stop", rivi)

    def test_vanhat_yleiskoodit_eivat_enaa_esiinny_lokissa(self):
        for kw in ({"status": 500, "runko": {}}, {"runko": llm_vastaus("")}, {"runko": llm_vastaus("x")}):
            self.feikki(**kw)
            self.aja()
        loki = self.loki_teksti()
        self.assertNotRegex(loki, r"virhekoodi=llm_virhe(\s|$)")
        self.assertNotIn("llm_virheellinen", loki)

    def test_kirjanpito_ja_suljettu_epaonnistuminen_ennallaan(self):
        self.feikki(status=500, runko={})
        self.aja()
        kulu = json.loads((self.arkisto / "kulu.json").read_text())
        self.assertEqual(kulu["paiva_kutsut"], 1)
        self.assertEqual(kulu["paiva_epaonnistuneet"], 1)
        self.assertGreater(kulu["paiva_usd"], 0)                 # varaus jaa voimaan
        self.assertEqual(self.ulos.count("Paivakatsaus"), 1)     # varaviesti tulostuu edelleen


class VirheluokatTesti(unittest.TestCase):
    """llm.kysy nostaa LlmVirhe:n, jossa on .koodi; tuloksen None-tapauksissa kaytto['virhekoodi']."""
    def test_koodit_kaytossa(self):
        for nimi in ("llm_aikakatkaisu", "llm_yhteys", "llm_vastaus_tyhja", "llm_vastaus_katkaistu", "llm_vastaus_ei_json", "llm_skeema"):
            self.assertIn(nimi, llm.VIRHEKOODIT)


if __name__ == "__main__":
    unittest.main()
