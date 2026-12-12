"""Testit: punainen/juice_tila.py. Testipalvelin on http.server 127.0.0.1:n satunnaisessa portissa; se
palauttaa Juice Shop v20.5.0:n /api/Challenges-vastauksen muotoista keksittya dataa (test_juice_pisteet)."""
import contextlib
import http.server
import io
import json
import os
import socket
import stat
import tempfile
import threading
import time
import unittest

from punainen import juice_pisteet as jp
from punainen import juice_tila as jt
from punainen.test_juice_pisteet import ennen_kuva, jalkeen_kuva


class _Kasittelija(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _vastaa(self):
        palvelin = self.server
        palvelin.pyynnot.append((self.command, self.path))
        tila, otsakkeet, runko, viive, tippa = palvelin.vastaus()
        if viive:
            time.sleep(viive)
        self.send_response(tila)
        for k, v in otsakkeet.items():
            if v is not None:  # None = otsake jatetaan pois (HTTP/1.0: runko loppuu yhteyden sulkeutumiseen)
                self.send_header(k, v)
        if "Content-Length" not in otsakkeet:
            self.send_header("Content-Length", str(len(runko)))
        self.end_headers()
        if self.command != "HEAD":
            try:
                if tippa:  # hidas tiputus: tavu kerrallaan, jokainen ennen socketin aikakatkaisua
                    for i in range(len(runko)):
                        self.wfile.write(runko[i:i + 1])
                        self.wfile.flush()
                        time.sleep(tippa)
                else:
                    self.wfile.write(runko)
            except OSError:
                pass

    do_GET = do_POST = do_HEAD = _vastaa


class RaakaPalvelin:
    """Yksi TCP-kuuntelija 127.0.0.1:ssa, joka lukee pyynnon otsakkeet ja kirjoittaa sitten palat viiveella.
    Kayttaa protokollatason hitaita vastauksia, joita http.server ei osaa tuottaa."""

    def __init__(self, testi, palat, viive):
        self.kuuntelija = socket.socket()
        self.kuuntelija.bind(("127.0.0.1", 0))
        self.kuuntelija.listen(1)
        self.loppu = threading.Event()
        testi.addCleanup(self.kuuntelija.close)
        testi.addCleanup(self.loppu.set)
        self.portti = self.kuuntelija.getsockname()[1]
        threading.Thread(target=self._aja, args=(palat, viive), daemon=True).start()

    def _aja(self, palat, viive):
        try:
            yhteys, _ = self.kuuntelija.accept()
        except OSError:
            return
        with yhteys:
            yhteys.settimeout(5)
            data = b""
            while b"\r\n\r\n" not in data:
                osa = yhteys.recv(4096)
                if not osa:
                    return
                data += osa
            for pala in palat:
                if self.loppu.is_set():
                    return
                try:
                    yhteys.sendall(pala)
                except OSError:
                    return
                time.sleep(viive)


def _ikuisesti(alku, toisto, n=400):
    yield alku
    for _ in range(n):
        yield toisto


class Palvelin(unittest.TestCase):
    def setUp(self):
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Kasittelija)
        self.srv.daemon_threads = True
        self.srv.pyynnot = []
        self.aseta(200, ennen_kuva())
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.kohde = "127.0.0.1:%d" % self.srv.server_address[1]
        self.url = "http://" + self.kohde
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def aseta(self, tila, runko, otsakkeet=None, viive=0, tippa=0):
        if not isinstance(runko, bytes):
            runko = json.dumps(runko).encode()
        self.srv.vastaus = lambda: (tila, otsakkeet or {"Content-Type": "application/json"}, runko, viive, tippa)

    def polku(self, nimi):
        return os.path.join(self.tmp.name, nimi)

    def cli(self, *argv):
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            rc = jt.main(list(argv))
        return rc, json.loads(ulos.getvalue())

    def sallittu(self, kohde):
        return kohde == self.kohde

    def assertHylatty(self, sana, *argv):
        rc, t = self.cli(*argv)
        self.assertEqual(rc, 2)
        self.assertEqual(t["tila"], "hylatty")
        self.assertIn(sana, t["syy"])
        return t


class Haku(Palvelin):
    def test_kelvollinen_vastaus_get_api_challenges(self):
        data = jt.hae(self.url, self.sallittu)
        self.assertEqual(data, ennen_kuva())
        self.assertEqual(self.srv.pyynnot, [("GET", "/api/Challenges")])

    def test_perus_url_polku_ja_kauttaviiva(self):
        jt.hae(self.url + "/juice/", self.sallittu)
        self.assertEqual(self.srv.pyynnot, [("GET", "/juice/api/Challenges")])

    def test_kohde_ei_sallittu_ei_pyyntoa(self):
        for tarkistin in (lambda k: False, lambda k: "kylla", lambda k: 1, lambda k: 1 / 0, lambda k: None):
            with self.assertRaises(jp.Hylkays) as cm:
                jt.hae(self.url, tarkistin)
            self.assertIn("ei ole sallittu", str(cm.exception))
        self.assertEqual(self.srv.pyynnot, [])

    def test_tarkistin_saa_host_port_muodon(self):
        nahty = []
        jt.hae(self.url, lambda k: nahty.append(k) or True)
        self.assertEqual(nahty, [self.kohde])
        self.assertEqual(jt.kohde_ja_osoite("https://Juice.lan")[0], "juice.lan:443")
        self.assertEqual(jt.kohde_ja_osoite("http://[::1]:3000")[0], "[::1]:3000")
        self.assertEqual(jt.kohde_ja_osoite("http://[0:0::1]:3000"), ("[::1]:3000", "http://[::1]:3000/api/Challenges"))
        self.assertEqual(jt.kohde_ja_osoite("http://juice.lan:3000/j/")[1], "http://juice.lan:3000/j/api/Challenges")

    def test_vaarat_osoitteet_hylataan_ennen_tarkistinta(self):
        kutsuttu = []
        portti = self.srv.server_address[1]
        for url in ("http://127.0.0.1%%3a%d" % portti, "http://127.0.0.1:%d/a/../x" % portti,
                    "http://127.0.0.1:%d/a%%2f.." % portti, "http://127.0.0.1:%d/a;b" % portti,
                    "http://2130706433:%d" % portti, "http://127.1:%d" % portti, "http://0x7f.1:%d" % portti,
                    "http://127.000.000.001:%d" % portti, "http://[::ffff:127.0.0.1]:%d" % portti,
                    "http://[::1/", "http://127.0.0.1:0/", "http://a_b.lan/", "http:\\\\127.0.0.1/", "",
                    "ftp://127.0.0.1/", "file:///etc/passwd", "http://u:p@127.0.0.1:1/", "http://127.0.0.1:1/?a=b",
                    "http://127.0.0.1:1/#x", "http:///x", "http://127.0.0.1:99999/", "http://127.0.0.1:1/ x", 42):
            with self.assertRaises(jp.Hylkays):
                jt.hae(url, lambda k: kutsuttu.append(k) or True)
        self.assertEqual(kutsuttu, [])
        self.assertEqual(self.srv.pyynnot, [])

    def test_uudelleenohjaus_hylataan(self):
        for tila in (301, 302, 303, 307, 308):
            self.aseta(tila, b"", {"Location": "http://127.0.0.1:1/api/Challenges"})
            with self.assertRaises(jp.Hylkays) as cm:
                jt.hae(self.url, self.sallittu)
            self.assertIn("uudelleenohjaus", str(cm.exception))
        self.assertEqual(len(self.srv.pyynnot), 5)  # yksi pyynto per yritys, Locationia ei seurattu

    def test_liian_suuri_vastaus(self):
        iso = b"[" + b" " * jp.MAX_TAVUT + b"]"
        self.aseta(200, iso)
        with self.assertRaises(jp.Hylkays) as cm:
            jt.hae(self.url, self.sallittu)
        self.assertIn("liian suuri", str(cm.exception))

    def test_liian_suuri_ilman_content_lengthia(self):
        # Ei Content-Length-otsaketta: luvun aikainen kokoraja ratkaisee.
        self.aseta(200, b"[" + b" " * (jp.MAX_TAVUT + 10) + b"]",
                   {"Content-Type": "application/json", "Content-Length": None})
        with self.assertRaises(jp.Hylkays) as cm:
            jt.hae(self.url, self.sallittu)
        self.assertIn("liian suuri", str(cm.exception))

    def test_vaara_json(self):
        self.aseta(200, b"<html>ei jsonia</html>")
        with self.assertRaises(jp.Hylkays) as cm:
            jt.hae(self.url, self.sallittu)
        self.assertIn("ei ole JSONia", str(cm.exception))

    def test_vaara_rakenne_hylataan_pistelaskurin_tarkistuksella(self):
        self.aseta(200, {"status": "error", "data": []})
        with self.assertRaises(jp.Hylkays) as cm:
            jt.hae(self.url, self.sallittu)
        self.assertIn("status/data", str(cm.exception))

    def test_vaara_status(self):
        for tila in (404, 500, 204):
            self.aseta(tila, ennen_kuva())
            with self.assertRaises(jp.Hylkays) as cm:
                jt.hae(self.url, self.sallittu)
            self.assertIn("HTTP-tila %d" % tila, str(cm.exception))

    def test_aikakatkaisu(self):
        self.aseta(200, ennen_kuva(), viive=2)
        alku = time.monotonic()
        with self.assertRaises(jp.Hylkays) as cm:
            jt.hae(self.url, self.sallittu, aikakatkaisu=0.3)
        self.assertIn("aikakatkaisu", str(cm.exception))
        self.assertLess(time.monotonic() - alku, 5.0)  # vaste 0.3 s; vara kuormitetulle koneelle

    def test_hidas_tiputus_ylittaa_kokonaisajan(self):
        self.aseta(200, ennen_kuva(), tippa=0.05)  # noin 3 kt * 0.05 s, kukin tavu alle socketin aikakatkaisun
        alku = time.monotonic()
        with self.assertRaises(jp.Hylkays) as cm:
            jt.hae(self.url, self.sallittu, aikakatkaisu=0.5)
        self.assertIn("aikakatkaisu", str(cm.exception))
        self.assertLess(time.monotonic() - alku, 5.0)

    def test_content_length_yli_rajan_hylataan_ennen_lukua(self):
        # Runko on pieni, mutta otsake ilmoittaa liian suuren koon: hylkays tulee otsakkeesta, ei luvusta.
        self.aseta(200, b"[]", {"Content-Type": "application/json", "Content-Length": str(jp.MAX_TAVUT + 1)})
        with self.assertRaises(jp.Hylkays) as cm:
            jt.hae(self.url, self.sallittu)
        self.assertIn("liian suuri", str(cm.exception))

    def test_syva_json_hylataan_hylkayksena(self):
        self.aseta(200, b"[" * 200000 + b"]" * 200000)
        with self.assertRaises(jp.Hylkays):
            jt.hae(self.url, self.sallittu)

    def assertKatkeaa(self, palat, viive):
        rp = RaakaPalvelin(self, palat, viive)
        alku = time.monotonic()
        with self.assertRaises(jp.Hylkays) as cm:
            jt.hae("http://127.0.0.1:%d" % rp.portti, lambda k: True, aikakatkaisu=0.4)
        self.assertIn("aikakatkaisu", str(cm.exception))
        self.assertLess(time.monotonic() - alku, 5.0)

    def test_loputtomat_100_continue_katkaistaan(self):
        self.assertKatkeaa(_ikuisesti(b"", b"HTTP/1.1 100 Continue\r\n\r\n"), 0.05)

    def test_otsakkeiden_tiputus_katkaistaan(self):
        self.assertKatkeaa(_ikuisesti(b"HTTP/1.1 200 OK\r\n", b"X-A: b\r\n"), 0.05)

    def test_chunked_trailer_tiputus_katkaistaan(self):
        alku = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n[]\r\n0\r\n"
        self.assertKatkeaa(_ikuisesti(alku, b"X-T: b\r\n"), 0.05)

    def test_yhteys_suljettu_portti(self):
        self.srv.shutdown()
        self.srv.server_close()
        with self.assertRaises(jp.Hylkays) as cm:
            jt.hae(self.url, self.sallittu, aikakatkaisu=2)
        self.assertIn("yhteysvirhe", str(cm.exception))

    def test_ymparisto_proxy_ei_ohjaa(self):
        vanhat = {k: os.environ.get(k) for k in ("http_proxy", "HTTP_PROXY", "no_proxy", "NO_PROXY")}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in vanhat.items()])
        for k in ("http_proxy", "HTTP_PROXY"):
            os.environ[k] = "http://127.0.0.1:1"
        for k in ("no_proxy", "NO_PROXY"):
            os.environ.pop(k, None)
        self.assertEqual(jt.hae(self.url, self.sallittu), ennen_kuva())


class Cli(Palvelin):
    def test_tallennus_0600_ja_tuloste(self):
        p = self.polku("ennen.json")
        rc, t = self.cli("--sallittu", self.kohde, self.url, p)
        self.assertEqual(rc, 0)
        self.assertEqual(t, {"tila": "tallennettu", "tiedosto": "ennen.json", "haasteita": 6, "ratkaistu": 1})
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        with open(p, encoding="utf-8") as f:
            self.assertEqual(json.load(f), ennen_kuva())
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.endswith(".tmp")], [])

    def test_ilman_sallittua_hylataan_ilman_pyyntoa(self):
        self.assertHylatty("--sallittu", self.url, self.polku("a.json"))
        self.assertHylatty("--sallittu", "--sallittu=", self.url, self.polku("a.json"))
        self.assertEqual(self.srv.pyynnot, [])
        self.assertFalse(os.path.exists(self.polku("a.json")))

    def test_vaara_sallittu_hylataan_ilman_pyyntoa(self):
        for s in ("127.0.0.1", "localhost:%d" % self.srv.server_address[1], "127.0.0.1:1", self.kohde + " "):
            self.assertHylatty("ei ole sallittu", "--sallittu", s, self.url, self.polku("a.json"))
        self.assertEqual(self.srv.pyynnot, [])

    def test_kayttovirheet(self):
        self.assertHylatty("kaytto", "--sallittu", self.kohde, self.url)
        self.assertHylatty("kaytto", "--sallittu", self.kohde, "--tuntematon", self.url, self.polku("a"))
        self.assertHylatty("kaytto", "--sallittu", self.kohde, "--sallittu", self.kohde, self.url, self.polku("a"))
        self.assertHylatty("kaytto", self.url, self.polku("a"), "--sallittu")

    def test_symlinkki_kohde_hylataan(self):
        oikea = self.polku("oikea.json")
        with open(oikea, "w") as f:
            f.write("koskematon")
        linkki = self.polku("linkki.json")
        os.symlink(oikea, linkki)
        self.assertHylatty("symlinkki", "--sallittu", self.kohde, self.url, linkki)
        with open(oikea) as f:
            self.assertEqual(f.read(), "koskematon")
        self.assertTrue(os.path.islink(linkki))

    def test_olemassa_oleva_0644_korvataan_0600(self):
        p = self.polku("vanha.json")
        with open(p, "w") as f:
            f.write("vanha")
        os.chmod(p, 0o644)
        self.assertEqual(self.cli("--sallittu", self.kohde, self.url, p)[0], 0)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)

    def test_puuttuva_hakemisto_hylataan(self):
        self.assertHylatty("tilapaistiedostoa", "--sallittu", self.kohde, self.url, self.polku("ei/ole/x.json"))

    def test_hakemisto_kohteena_hylataan(self):
        self.assertHylatty("tavallinen", "--sallittu", self.kohde, self.url, self.tmp.name)

    def test_hylatty_vastaus_ei_kirjoita_tiedostoa(self):
        p = self.polku("x.json")
        self.aseta(302, b"", {"Location": "http://example.invalid/"})
        self.assertHylatty("uudelleenohjaus", "--sallittu", self.kohde, self.url, p)
        self.assertFalse(os.path.exists(p))
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_koko_ketju_kaksi_hakua_ja_pistelaskuri(self):
        ennen, jalkeen = self.polku("ennen.json"), self.polku("jalkeen.json")
        self.assertEqual(self.cli("--sallittu", self.kohde, self.url, ennen)[0], 0)
        self.aseta(200, jalkeen_kuva())
        self.assertEqual(self.cli("--sallittu=" + self.kohde, self.url, jalkeen)[0], 0)
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            rc = jp.main([ennen, jalkeen])
        t = json.loads(ulos.getvalue())
        self.assertEqual(rc, 0)
        self.assertEqual((t["ratkaistu_ennen"], t["ratkaistu_jalkeen"], t["uudet_ratkaisut"]), (1, 4, 3))
        self.assertEqual([u["avain"] for u in t["uudet"]],
                         ["testiBetaChallenge", "testiEpsilonChallenge", "testiGammaChallenge"])
        self.assertEqual(self.srv.pyynnot, [("GET", "/api/Challenges")] * 2)


if __name__ == "__main__":
    unittest.main()
