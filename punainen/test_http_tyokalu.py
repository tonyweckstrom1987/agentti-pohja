"""Testit: punainen/http_tyokalu.py oikeita paikallisia HTTP-palvelimia vastaan (127.0.0.1, satunnaiset portit).

Kaksi palvelinta: "sallittu" ja "kielletty". tarkista_kohde sallii vain sallitun palvelimen portin.
Kielletty palvelin laskee jokaisen saapuneen pyynnon, joten vastakoe nakee, paasiko pyynto perille.
"""
import http.server
import threading
import unittest
import urllib.parse
import urllib.request
from unittest import mock

from punainen import http_tyokalu as ht


class _Kasittelija(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _vastaa(self, tila, runko=b"", otsakkeet=()):
        self.send_response(tila)
        for nimi, arvo in otsakkeet:
            self.send_header(nimi, arvo)
        self.send_header("Content-Length", str(len(runko)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(runko)

    def _kasittele(self):
        p = self.server
        with p.lukko:
            p.pyynnot.append((self.command, self.path, dict(self.headers)))
        pituus = int(self.headers.get("Content-Length") or 0)
        runko = self.rfile.read(pituus) if pituus else b""
        polku = urllib.parse.urlsplit(self.path).path
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        if polku == "/ok":
            self._vastaa(200, b"hei maailma", [("Content-Type", "text/plain"),
                                               ("Set-Cookie", "istunto=" + "x" * 300)])
        elif polku == "/kaiku":
            self._vastaa(200, ("%s %s" % (self.command, runko.decode())).encode())
        elif polku == "/ohjaa":
            self._vastaa(int(q.get("tila", ["302"])[0]), b"", [("Location", q["kohde"][0])])
        elif polku == "/silmukka":
            self._vastaa(302, b"", [("Location", "/silmukka")])
        elif polku == "/pitka":
            self._vastaa(200, b"a" * 20000)
        elif polku == "/ei-loydy":
            self._vastaa(404, b"puuttuu")
        else:
            self._vastaa(500, b"")

    do_GET = do_HEAD = do_POST = _kasittele


def _kaynnista():
    palvelin = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Kasittelija)
    palvelin.pyynnot = []
    palvelin.lukko = threading.Lock()
    threading.Thread(target=palvelin.serve_forever, daemon=True).start()
    return palvelin


class Pohja(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sallittu = _kaynnista()
        cls.kielletty = _kaynnista()
        cls.s_url = "http://127.0.0.1:%d" % cls.sallittu.server_address[1]
        cls.k_url = "http://127.0.0.1:%d" % cls.kielletty.server_address[1]

    @classmethod
    def tearDownClass(cls):
        for p in (cls.sallittu, cls.kielletty):
            p.shutdown()
            p.server_close()

    def setUp(self):
        for p in (self.sallittu, self.kielletty):
            with p.lukko:
                p.pyynnot.clear()
        self.tarkistetut = []

    def tarkista(self, url):
        self.tarkistetut.append(url)
        return urllib.parse.urlsplit(url).port == self.sallittu.server_address[1]

    def tyokalu(self, tarkista=None, **kw):
        t = ht.tee_http_tyokalu(tarkista or self.tarkista, aikakatkaisu=5, **kw)
        return t["http"]["funktio"]

    def ohjaus(self, kohde, tila=302):
        return "%s/ohjaa?tila=%d&kohde=%s" % (self.s_url, tila, urllib.parse.quote(kohde, safe=""))


class TestSopimus(Pohja):
    def test_sopimuksen_muoto(self):
        t = ht.tee_http_tyokalu(self.tarkista)
        self.assertEqual(list(t), ["http"])
        self.assertEqual(t["http"]["kohdeargumentit"], ["url"])
        self.assertTrue(callable(t["http"]["funktio"]))
        self.assertEqual(t["http"]["parametrit"]["required"], ["url"])
        self.assertIn("kuvaus", t["http"])


class TestHttp(Pohja):
    def test_a_suora_get(self):
        tulos = self.tyokalu()(self.s_url + "/ok")
        self.assertTrue(tulos.startswith("tila: 200\n"), tulos)
        self.assertIn("Content-Type: text/plain", tulos)
        self.assertIn("hei maailma", tulos)
        # Set-Cookie lyhennetaan
        evaste = [r for r in tulos.splitlines() if r.startswith("Set-Cookie: ")][0]
        self.assertLess(len(evaste), 200)
        self.assertTrue(evaste.endswith("..."))

    def test_post_ja_head(self):
        self.assertIn("POST abc", self.tyokalu()(self.s_url + "/kaiku", metodi="post", runko="abc"))
        tulos = self.tyokalu()(self.s_url + "/ok", metodi="HEAD")
        self.assertTrue(tulos.startswith("tila: 200"))
        self.assertNotIn("hei maailma", tulos)

    def test_404_palauttaa_tilan(self):
        tulos = self.tyokalu()(self.s_url + "/ei-loydy")
        self.assertTrue(tulos.startswith("tila: 404"), tulos)
        self.assertIn("puuttuu", tulos)

    def test_b_ohjaus_kiellettyyn_hylataan_eika_pyyntoa_tule(self):
        tulos = self.tyokalu()(self.ohjaus(self.k_url + "/ok"))
        self.assertEqual(tulos, ht.HYLATTY)
        self.assertEqual(len(self.kielletty.pyynnot), 0)
        self.assertEqual(len(self.sallittu.pyynnot), 1)
        self.assertEqual(self.tarkistetut[-1], self.k_url + "/ok")

    def test_b_vastakoe_ilman_tarkistusta_pyynto_menisi_perille(self):
        tulos = self.tyokalu(tarkista=lambda url: True)(self.ohjaus(self.k_url + "/ok"))
        self.assertTrue(tulos.startswith("tila: 200"), tulos)
        self.assertEqual(len(self.kielletty.pyynnot), 1)

    def test_b_kaikki_ohjauskoodit_tarkistetaan(self):
        for tila in ht.OHJAUSKOODIT:
            with self.subTest(tila=tila):
                self.assertEqual(self.tyokalu()(self.ohjaus(self.k_url + "/ok", tila)), ht.HYLATTY)
        self.assertEqual(len(self.kielletty.pyynnot), 0)

    def test_c_suhteellinen_location(self):
        tulos = self.tyokalu()(self.ohjaus("/ok"))
        self.assertTrue(tulos.startswith("tila: 200"), tulos)
        self.assertIn("ohjaukset: 1", tulos)
        self.assertEqual(self.tarkistetut[-1], self.s_url + "/ok")
        tulos = self.tyokalu()(self.ohjaus("ok"))  # ilman kauttaviivaa: ratkaistaan /ohjaa-polun suhteen
        self.assertIn("hei maailma", tulos)

    def test_d_ohjaussilmukka_pysahtyy_rajaan(self):
        tulos = self.tyokalu(max_ohjaukset=3)(self.s_url + "/silmukka")
        self.assertTrue(tulos.startswith("virhe: liikaa uudelleenohjauksia (3)"), tulos)
        self.assertEqual(len(self.sallittu.pyynnot), 4)  # alkuperainen + 3 hyppya

    def test_e_skeemat_ja_metodi_hylataan_ilman_verkkoa(self):
        avaaja = mock.Mock()
        tarkista = mock.Mock(return_value=True)
        h = ht.tee_http_tyokalu(tarkista, avaaja=avaaja)["http"]["funktio"]
        self.assertIn("vain http", h("file:///etc/passwd"))
        self.assertIn("vain http", h("ftp://127.0.0.1/"))
        self.assertIn("vain http", h("http:///polku"))
        self.assertIn("metodi ei sallittu", h(self.s_url + "/ok", metodi="DELETE"))
        self.assertIn("metodi ei sallittu", h(self.s_url + "/ok", metodi="CONNECT"))
        self.assertIn("runko vain POST", h(self.s_url + "/ok", runko="x"))
        self.assertIn("otsake ei sallittu", h(self.s_url + "/ok", otsakkeet={"Host": "muu"}))
        self.assertIn("otsake ei sallittu", h(self.s_url + "/ok", otsakkeet={"X": "a\r\nB: c"}))
        avaaja.open.assert_not_called()
        tarkista.assert_not_called()
        self.assertEqual(len(self.sallittu.pyynnot), 0)

    def test_e_ohjaus_file_skeemaan_hylataan(self):
        tulos = self.tyokalu(tarkista=lambda url: True)(self.ohjaus("file:///etc/passwd"))
        self.assertTrue(tulos.startswith("hylatty: skeema"), tulos)

    def test_f_tarkistuksen_poikkeus_on_kielto(self):
        def rikki(url):
            if "/ohjaa" in url:
                return True
            raise RuntimeError("salainen viesti")
        tulos = self.tyokalu(tarkista=rikki)(self.ohjaus(self.k_url + "/ok"))
        self.assertEqual(tulos, ht.HYLATTY)
        self.assertEqual(len(self.kielletty.pyynnot), 0)
        self.assertEqual(len(self.sallittu.pyynnot), 1)  # vain /ohjaa
        # Vain tasan True sallii: totuusarvoltaan tosi muu arvo kieltaa.
        self.assertEqual(self.tyokalu(tarkista=lambda url: "kylla")(self.s_url + "/ok"), ht.HYLATTY)
        self.assertEqual(len(self.sallittu.pyynnot), 1)

    def test_alkuperainen_url_tarkistetaan(self):
        self.assertEqual(self.tyokalu()(self.k_url + "/ok"), ht.HYLATTY)
        self.assertEqual(len(self.kielletty.pyynnot), 0)

    def test_g_pitka_runko_katkaistaan(self):
        tulos = self.tyokalu(max_runko=100)(self.s_url + "/pitka")
        runko = tulos.split("\n\n", 1)[1]
        self.assertTrue(runko.startswith("a" * 100))
        self.assertNotIn("a" * 101, runko)
        self.assertIn("[katkaistu 100 merkkiin]", runko)

    def test_verkkovirheesta_vain_tyyppi(self):
        palvelin = _kaynnista()
        portti = palvelin.server_address[1]
        palvelin.shutdown()
        palvelin.server_close()
        tulos = self.tyokalu(tarkista=lambda url: True)("http://127.0.0.1:%d/ok" % portti)
        self.assertEqual(tulos, "virhe: URLError")

    def test_post_303_muuttuu_getiksi_ja_307_sailyttaa(self):
        h = self.tyokalu()
        self.assertIn("GET ", h(self.ohjaus("/kaiku", 303), metodi="POST", runko="abc"))
        self.assertIn("POST abc", h(self.ohjaus("/kaiku", 307), metodi="POST", runko="abc"))

    def test_otsakkeet_pudotetaan_toiseen_alkuperaan(self):
        h = self.tyokalu(tarkista=lambda url: True)
        h(self.ohjaus(self.k_url + "/ok"), otsakkeet={"Authorization": "Bearer testi"})
        self.assertIn("Authorization", self.sallittu.pyynnot[0][2])
        self.assertNotIn("Authorization", self.kielletty.pyynnot[0][2])

    def test_ympariston_proxya_ei_kayteta(self):
        with mock.patch.dict("os.environ", {"http_proxy": self.k_url, "HTTP_PROXY": self.k_url,
                                            "no_proxy": "", "NO_PROXY": ""}):
            tulos = self.tyokalu()(self.s_url + "/ok")
        self.assertIn("hei maailma", tulos)
        self.assertEqual(len(self.kielletty.pyynnot), 0)


if __name__ == "__main__":
    unittest.main()
