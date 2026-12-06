"""Komentoistunnon (komentovalittajan asiakas) testit.

Osa testeista kayttaa korvaavaa avaajaa (ei verkkoa). TestOikeaValittaja kaynnistaa oikean komentovalittajan
(aivo/komentovalittaja.py: Valittaja + Palvelin) osoitteeseen 127.0.0.1 korvikekaynnistajalla, joka ajaa komennot
testin omana kayttajana (sama malli kuin test_komentovalittaja). Verkkoa ulos ei kayteta.
"""
import io
import json
import os
import pathlib
import re
import subprocess
import tempfile
import threading
import unittest
import urllib.error

from aivo import komentoistunto as ki
from aivo import komentovalittaja as kv
from aivo.agentti import protokolla, tyokalut

TUNNUS = "K" * 20 + "m" * 12 + "7" * 4
TUNNISTE = "nollaus_" + "c3" * 16
OSOITE = "http://127.0.0.1:9"


def kirjoita(polku, sisalto, oikeudet=0o600):
    fd = os.open(polku, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, oikeudet)
    with os.fdopen(fd, "w") as f:
        f.write(sisalto)
    os.chmod(polku, oikeudet)


def vastaus(**muutokset):
    d = {"paluukoodi": 0, "kesto_ms": 5, "tavuja": 4, "sha256": "0" * 64, "tuloste": "hei\n", "tuloste_loppu": "",
         "ohitettu_tavuja": 0, "katkaistu": False, "aikaraja_ylittyi": False}
    d.update(muutokset)
    return d


class _Vastaus:
    def __init__(self, raaka):
        self.raaka = raaka

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return self.raaka if n < 0 else self.raaka[:n]


class Korvike:
    """urlopen-yhteensopiva: palauttaa jonossa olevat raakavastaukset (bytes) tai nostaa poikkeuksen."""

    def __init__(self, *vastaukset):
        self.vastaukset = list(vastaukset)
        self.pyynnot = []

    def __call__(self, pyynto, timeout=None):
        self.pyynnot.append((pyynto, timeout))
        v = self.vastaukset.pop(0)
        if isinstance(v, BaseException):
            raise v
        return _Vastaus(v)


def json_tavut(d):
    return json.dumps(d).encode("utf-8")


class Pohja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hak = self.tmp.name
        self.tunnus = os.path.join(self.hak, "tunnus")
        kirjoita(self.tunnus, TUNNUS + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def istunto(self, *vastaukset, loki=None):
        korvike = Korvike(json_tavut({"nollaustunniste": TUNNISTE}), *vastaukset)
        ist = ki.Komentoistunto(OSOITE, self.tunnus, loki=loki, avaa=korvike)
        ist.aloita()
        return ist, korvike


class TestRajat(unittest.TestCase):
    def test_rajat_samat_kuin_valittajassa(self):
        self.assertEqual(ki.KOMENTO_MAX_MERKKIA, kv.KOMENTO_MAX_MERKKIA)
        self.assertEqual((ki.AIKARAJA_MIN_S, ki.AIKARAJA_MAX_S), (kv.AIKARAJA_MIN_S, kv.AIKARAJA_MAX_S))
        self.assertEqual((ki.TULOSTE_MAX_TAVUA, ki.KEHYS_MAX_TAVUA), (kv.TULOSTE_MAX_TAVUA, kv.KEHYS_MAX_TAVUA))
        self.assertEqual(tyokalut.RAJA_KOMENTO, kv.KOMENTO_MAX_MERKKIA)
        self.assertEqual((tyokalut.AIKARAJA_MIN_S, tyokalut.AIKARAJA_MAX_S), (kv.AIKARAJA_MIN_S, kv.AIKARAJA_MAX_S))
        self.assertEqual(ki.TUNNISTE_RE.pattern, kv.TUNNISTE_RE.pattern.strip("^$"))

    def test_virhekoodit_lahteista_paastetaan_mallille(self):
        juuri = pathlib.Path(__file__).resolve().parent
        koodit = set()
        for nimi, luokka in (("komentoistunto.py", "KomentoVirhe"), ("komentovalittaja.py", "Virhe")):
            teksti = (juuri / nimi).read_text(encoding="utf-8")
            koodit |= set(re.findall(r"\b%s\(\"([a-z_]+)\"" % luokka, teksti))
        self.assertGreater(len(koodit), 25)
        for koodi in sorted(koodit):
            self.assertTrue(tyokalut.KOMENTOKOODI_RE.fullmatch(koodi), koodi)
        for koodi in ("yhteysvirhe (URLError)", "tunnus_puuttuu (FileNotFoundError)", "http_502"):
            self.assertTrue(tyokalut.KOMENTOKOODI_RE.fullmatch(koodi), koodi)
        for vapaa in ("abcdef0123456789", "ei_istuntoa x", "yhteysvirhe (salainen teksti)", TUNNUS):
            self.assertIsNone(tyokalut.KOMENTOKOODI_RE.fullmatch(vapaa), vapaa)

    def test_osoite(self):
        self.assertEqual(ki.tarkista_osoite("http://127.0.0.1:8710"), "http://127.0.0.1:8710")
        self.assertEqual(ki.tarkista_osoite("http://[::1]:8710/"), "http://[::1]:8710")
        for huono in ("https://127.0.0.1:1", "http://127.0.0.1", "http://a:b@127.0.0.1:1", "http://127.0.0.1:1/x",
                      "http://127.0.0.1:1?a=1", "http://127.0.0.1:1#x", "http://127.0.0.1:1 ", "", None, "x" * 300):
            with self.assertRaises(ki.KomentoVirhe, msg=repr(huono)):
                ki.tarkista_osoite(huono)


class TestTunnus(Pohja):
    def test_tunnus_vaatii_0600(self):
        os.chmod(self.tunnus, 0o640)
        with self.assertRaises(ki.KomentoVirhe) as cm:
            ki.lue_tunnus(self.tunnus)
        self.assertEqual(str(cm.exception), "tunnuksen_oikeudet")

    def test_linkki_ja_puuttuva(self):
        linkki = os.path.join(self.hak, "linkki")
        os.symlink(self.tunnus, linkki)
        with self.assertRaises(ki.KomentoVirhe) as cm:
            ki.lue_tunnus(linkki)
        self.assertTrue(str(cm.exception).startswith("tunnus_puuttuu ("))
        with self.assertRaises(ki.KomentoVirhe):
            ki.lue_tunnus(os.path.join(self.hak, "ei"))

    def test_tunnus_kulkee_vain_otsakkeessa(self):
        ist, korvike = self.istunto(json_tavut(vastaus()))
        teksti = ist.komento("echo hei", 5)
        pyynto = korvike.pyynnot[-1][0]
        self.assertEqual(pyynto.get_header("Authorization"), "Bearer " + TUNNUS)
        self.assertNotIn(TUNNUS, teksti)
        self.assertNotIn(TUNNUS, pyynto.data.decode())
        self.assertEqual(json.loads(pyynto.data), {"komento": "echo hei", "aikaraja_s": 5})
        self.assertEqual(korvike.pyynnot[-1][1], 5 + ki.AIKARAJA_VARA_S)


class TestVastaus(Pohja):
    def test_rikkinainen_json_hylataan(self):
        for raaka in (b"{rikki", b"\xff\xfe", b"[1, 2]", b'"teksti"', b"[" * 100000):
            ist, _ = self.istunto(raaka)
            with self.assertRaises(ki.KomentoVirhe, msg=raaka[:10]) as cm:
                ist.aja("echo x", 5)
            self.assertEqual(str(cm.exception), "vastaus_ei_kelpaa")

    def test_liian_suuri_vastaus_hylataan(self):
        raaka = json_tavut(vastaus(tuloste="a" * ki.VASTAUS_MAX_TAVUA))
        ist, _ = self.istunto(raaka)
        with self.assertRaises(ki.KomentoVirhe) as cm:
            ist.aja("echo x", 5)
        self.assertEqual(str(cm.exception), "vastaus_liian_suuri")

    def test_raja_mahtuu(self):
        pohja = len(json_tavut(vastaus(tuloste="")))
        raaka = json_tavut(vastaus(tuloste="a" * (ki.VASTAUS_MAX_TAVUA - pohja)))
        self.assertEqual(len(raaka), ki.VASTAUS_MAX_TAVUA)
        ist, _ = self.istunto(raaka)
        self.assertEqual(len(ist.aja("echo x", 5)["tuloste"]), ki.VASTAUS_MAX_TAVUA - pohja)

    def test_vaarat_kentat_hylataan(self):
        for muutos in ({"paluukoodi": "0"}, {"paluukoodi": True}, {"paluukoodi": 999}, {"kesto_ms": -1},
                       {"tavuja": 1.5}, {"sha256": "x" * 64}, {"sha256": "0" * 63}, {"tuloste": None},
                       {"tuloste_loppu": 5}, {"katkaistu": 1}, {"aikaraja_ylittyi": "false"},
                       {"ohitettu_tavuja": 2 ** 60}):
            with self.assertRaises(ki.KomentoVirhe, msg=repr(muutos)):
                ki.tarkista_vastaus(vastaus(**muutos))
        d = vastaus()
        del d["sha256"]
        with self.assertRaises(ki.KomentoVirhe):
            ki.tarkista_vastaus(d)
        # ylimaaraiset kentat eivat kulje eteenpain
        self.assertNotIn("muu", ki.tarkista_vastaus(vastaus(muu="x")))

    def test_http_virhe_vain_koodina(self):
        def http_virhe(tila, runko):
            return urllib.error.HTTPError(OSOITE + "/komento", tila, "x", {}, io.BytesIO(runko))
        ist, _ = self.istunto(http_virhe(409, b'{"virhe": "ei_istuntoa"}'),
                              http_virhe(500, b'{"virhe": "Salainen Teksti"}'),
                              http_virhe(502, b"<html>"),
                              ConnectionRefusedError("osoite ei vastaa"))
        for odotettu in ("ei_istuntoa", "http_500", "http_502", "yhteysvirhe (ConnectionRefusedError)"):
            with self.assertRaises(ki.KomentoVirhe) as cm:
                ist.aja("echo x", 5)
            self.assertEqual(str(cm.exception), odotettu)

    def test_ilman_aloitusta_ei_ajeta(self):
        korvike = Korvike()
        ist = ki.Komentoistunto(OSOITE, self.tunnus, avaa=korvike)
        with self.assertRaises(ki.KomentoVirhe) as cm:
            ist.aja("echo x", 5)
        self.assertEqual(str(cm.exception), "ei_aloitettu")
        self.assertEqual(korvike.pyynnot, [])

    def test_aloitus_tarkistaa_tunnisteen(self):
        korvike = Korvike(json_tavut({"nollaustunniste": "lyhyt"}))
        ist = ki.Komentoistunto(OSOITE, self.tunnus, avaa=korvike)
        with self.assertRaises(ki.KomentoVirhe):
            ist.aloita()
        self.assertIsNone(ist.nollaustunniste)
        hyvaksytyt = []
        korvike = Korvike(json_tavut({"nollaustunniste": TUNNISTE}))
        ist = ki.Komentoistunto(OSOITE, self.tunnus, avaa=korvike)
        self.assertEqual(ist.aloita(hyvaksyja=hyvaksytyt.append), TUNNISTE)
        self.assertEqual(hyvaksytyt, [TUNNISTE])

    def test_syotteen_rajat_ennen_verkkoa(self):
        ist, korvike = self.istunto()
        for komento, aikaraja in (("x" * 4001, 5), ("", 5), ("a\x00b", 5), ("echo", 0), ("echo", 601),
                                  ("echo", True), ("echo", "5")):
            with self.assertRaises(ki.KomentoVirhe):
                ist.aja(komento, aikaraja)
        self.assertEqual(len(korvike.pyynnot), 1)  # vain /aloita


class TestMallille(unittest.TestCase):
    def test_lyhyt_tuloste_sellaisenaan(self):
        teksti = ki.mallille(ki.tarkista_vastaus(vastaus(tuloste="rivi\x1b[31m\n")))
        self.assertEqual(teksti, "paluukoodi=0 kesto_ms=5 tavuja=4\nrivi\\x1b[31m\n")

    def test_pitka_tuloste_katkaistaan_12000_4000(self):
        tuloste = "A" * 12_000 + "K" * 5_000 + "L" * 4_000
        v = ki.tarkista_vastaus(vastaus(tuloste=tuloste, tavuja=len(tuloste)))
        teksti = ki.mallille(v, lokissa=True)
        otsake, runko = teksti.split("\n", 1)
        alku, rivi, loppu = runko.split("\n")
        self.assertEqual(alku, "A" * 12_000)
        self.assertEqual(rivi, "[katkaistu: 21000 tavua; koko tuloste lokissa]")
        self.assertEqual(loppu, "L" * 4_000)

    def test_raja_tasan_16000_ei_katkaise(self):
        v = ki.tarkista_vastaus(vastaus(tuloste="a" * 16_000))
        self.assertNotIn("[katkaistu", ki.mallille(v))

    def test_valittajan_katkaisema_kayttaa_loppukenttaa(self):
        v = ki.tarkista_vastaus(vastaus(tuloste="A" * 20_000, tuloste_loppu="x" * 100 + "L" * 4_000,
                                        tavuja=3_000_000, katkaistu=True, ohitettu_tavuja=2_000_000))
        teksti = ki.mallille(v, lokissa=False)
        self.assertIn("\n[katkaistu: 3000000 tavua; tulostetta ei tallennettu]\n", teksti)
        self.assertTrue(teksti.endswith("\n" + "L" * 4_000))
        self.assertLessEqual(len(teksti), 16_000 + 200)

    def test_aikaraja_nakyy_otsakkeessa(self):
        v = ki.tarkista_vastaus(vastaus(paluukoodi=-9, aikaraja_ylittyi=True))
        self.assertTrue(ki.mallille(v).startswith("paluukoodi=-9 kesto_ms=5 tavuja=4 aikaraja_ylittyi\n"))


class TestTulosteloki(Pohja):
    def test_loki_kirjoitetaan_ja_katkaisurivi_kertoo_sen(self):
        polku = os.path.join(self.hak, "tulosteet.jsonl")
        tuloste = "a" * 20_000
        ist, _ = self.istunto(json_tavut(vastaus(tuloste=tuloste, tavuja=20_000)), loki=ki.Tulosteloki(polku))
        teksti = ist.komento("seq 1 9999", 5)
        self.assertIn("[katkaistu: 20000 tavua; koko tuloste lokissa]", teksti)
        self.assertEqual(os.stat(polku).st_mode & 0o777, 0o600)
        with open(polku) as f:
            rivi = json.loads(f.read())
        self.assertEqual((rivi["komento"], rivi["tuloste"]), ("seq 1 9999", tuloste))
        with open(polku) as f:
            self.assertNotIn(TUNNUS, f.read())

    def test_lokin_virhe_ei_vaita_tallennusta(self):
        polku = os.path.join(self.hak, "tulosteet.jsonl")
        os.symlink(os.path.join(self.hak, "muu"), polku)
        ist, _ = self.istunto(json_tavut(vastaus(tuloste="a" * 20_000, tavuja=20_000)), loki=ki.Tulosteloki(polku))
        self.assertIn("tulostetta ei tallennettu]", ist.komento("echo", 5))


class TestOikeaValittaja(Pohja):
    """Oikea komentovalittaja paikallisesti (127.0.0.1), korvikekaynnistaja ilman kayttajanvaihtoa."""

    def setUp(self):
        super().setUp()
        self.nollaus = os.path.join(self.hak, "nollaustunniste")
        self.tila = os.path.join(self.hak, "tila")
        self.tyo = os.path.join(self.hak, "tyo")
        os.mkdir(self.tila, 0o700)
        os.mkdir(self.tyo, 0o700)
        kirjoita(self.nollaus, TUNNISTE + "\n")
        self.loki = io.StringIO()

        def kaynnista(argv, **liput):  # korvike: ei kayttajanvaihtoa
            return subprocess.Popen(argv, cwd=self.tyo, env=kv.ymparisto(self.tyo, "testi"), **liput)

        self.valittaja = kv.Valittaja(TUNNUS, kaynnista, self.nollaus, self.tila, loki=self.loki)
        self.palvelin = kv.Palvelin(("127.0.0.1", 0), kv.tee_kasittelija(self.valittaja), {"127.0.0.1"},
                                    kirjaa=self.valittaja.kirjaa)
        self.saie = threading.Thread(target=self.palvelin.serve_forever, daemon=True)
        self.saie.start()
        self.osoite = "http://127.0.0.1:%d" % self.palvelin.server_address[1]

    def tearDown(self):
        self.palvelin.shutdown()
        self.palvelin.server_close()
        super().tearDown()

    def test_kutsu_tyokalun_kautta(self):
        kirjanpito = kv.Nollauskirjanpito(self.nollaus, os.path.join(self.hak, "kaytetyt122"))
        ist = ki.Komentoistunto(self.osoite, self.tunnus, loki=ki.Tulosteloki(os.path.join(self.hak, "t.jsonl")))
        self.assertEqual(ist.aloita(hyvaksyja=kirjanpito.hyvaksy), TUNNISTE)
        t = tyokalut.suorita(self.tyo, "komento", {"komento": "echo hei; printf 'x\\033y'; exit 3",
                                                   "aikaraja_s": 10}, ajo=ist)
        self.assertTrue(t.ok, t.teksti)
        self.assertFalse(t.valmis)
        self.assertEqual(t.teksti.split("\n")[0].split(" ")[0], "paluukoodi=3")
        self.assertEqual(t.teksti.split("\n", 1)[1], "hei\nx\\x1by")
        self.assertNotIn(TUNNUS, t.teksti)
        self.assertNotIn("hei", self.loki.getvalue())  # valittajan loki ei sisalla tulostetta
        # toinen aloitus samalla tunnisteella hylataan valittajassa
        t2 = ki.Komentoistunto(self.osoite, self.tunnus)
        with self.assertRaises(ki.KomentoVirhe) as cm:
            t2.aloita()
        self.assertEqual(str(cm.exception), "tunniste_kaytetty")

    def test_suuri_tuloste_katkaistaan_mallille(self):
        ist = ki.Komentoistunto(self.osoite, self.tunnus)
        ist.aloita()
        komento = "printf 'ALKU'; head -c 3000000 /dev/zero | tr '\\0' m; printf 'LOPPU'"
        t = tyokalut.suorita(self.tyo, "komento", {"komento": komento, "aikaraja_s": 60}, ajo=ist)
        self.assertTrue(t.ok, t.teksti[:200])
        otsake, alku, rivi, loppu = t.teksti.split("\n")
        self.assertIn("tavuja=3000009", otsake)
        self.assertEqual(alku, "ALKU" + "m" * 11_996)
        self.assertEqual(rivi, "[katkaistu: 3000009 tavua; tulostetta ei tallennettu]")
        self.assertEqual(loppu, "m" * 3_995 + "LOPPU")

    def test_aikaraja_ja_vaara_tunnus(self):
        ist = ki.Komentoistunto(self.osoite, self.tunnus)
        ist.aloita()
        t = tyokalut.suorita(self.tyo, "komento", {"komento": "echo a; sleep 30", "aikaraja_s": 1}, ajo=ist)
        self.assertTrue(t.ok)
        self.assertIn(" aikaraja_ylittyi\na\n", t.teksti + "\n")
        kirjoita(self.tunnus, "V" * 36)
        t = tyokalut.suorita(self.tyo, "komento", {"komento": "echo a", "aikaraja_s": 5}, ajo=ist)
        self.assertEqual((t.ok, t.teksti), (False, "komento: tunnistus"))

    def test_ilman_istuntoa_valittaja_hylkaa(self):
        ist = ki.Komentoistunto(self.osoite, self.tunnus)
        ist.nollaustunniste = TUNNISTE  # ohitetaan paikallinen tarkistus: valittaja itse vaatii /aloita-kutsun
        t = tyokalut.suorita(self.tyo, "komento", {"komento": "echo a", "aikaraja_s": 5}, ajo=ist)
        self.assertFalse(t.ok)
        self.assertTrue(t.teksti.startswith("komento: ei_istuntoa ("), t.teksti)


class TestRakenne(unittest.TestCase):
    def test_ajonimet(self):
        self.assertEqual(set(protokolla.AJONIMET), set(tyokalut.AJOTYOKALUT))

    def test_regex_fullmatch(self):
        teksti = pathlib.Path(ki.__file__).read_text(encoding="utf-8")
        self.assertNotIn(".match(", teksti)
        self.assertNotIn(".search(", teksti)


if __name__ == "__main__":
    unittest.main()
