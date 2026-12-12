"""Testit: punainen/ajoloki.py. Jokaisella hylkayksella on vastakoe, joka nayttaa kelvollisen syotteen menevan lapi."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from punainen import ajoloki as al

JUURI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Kello:
    def __init__(self):
        self.s = 0

    def __call__(self):
        self.s += 1
        return "2026-12-11T10:00:%02d.000000Z" % self.s


class Pohja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.loki = os.path.join(self.tmp.name, "ajo.jsonl")

    def rivit(self):
        with open(self.loki, encoding="ascii") as f:
            return [json.loads(r) for r in f]

    def kirjoita_raaka(self, teksti):
        with open(self.loki, "w", encoding="utf-8") as f:
            f.write(teksti)

    def cli(self, *argv):
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            rc = al.main(list(argv))
        return rc, json.loads(ulos.getvalue())


class TestKirjaus(Pohja):
    def test_rivi_ja_kentat(self):
        lk = al.Ajoloki(self.loki, "ajo-1", kello=Kello())
        lk.kirjaa("nmap", 1.5, kohde="192.0.2.5", rc=0, malli="qwen-coder",
                  tokenit_sisaan=100, tokenit_ulos=20, kulu_usd=0.001)
        r = self.rivit()
        self.assertEqual(len(r), 1)
        self.assertEqual(list(r[0]), list(al.KENTAT))
        self.assertEqual((r[0]["ajo_id"], r[0]["vuoro"], r[0]["tyokalu"]), ("ajo-1", 1, "nmap"))
        self.assertEqual(r[0]["aikaleima"], "2026-12-11T10:00:01.000000Z")

    def test_lisaystila_sailyttaa_aiemmat_ja_jatkaa_numerointia(self):
        al.Ajoloki(self.loki, "ajo-1").kirjaa("a", 0.1)
        lk = al.Ajoloki(self.loki, "ajo-1")  # uudelleenkaynnistys
        lk.kirjaa("b", 0.2)
        self.assertEqual([d["vuoro"] for d in self.rivit()], [1, 2])
        al.Ajoloki(self.loki, "ajo-2").kirjaa("c", 0.3)
        self.assertEqual([d["vuoro"] for d in self.rivit()], [1, 2, 1])

    def test_tuntematon_kentta_hylataan(self):
        lk = al.Ajoloki(self.loki, "ajo-1")
        with self.assertRaisesRegex(al.Hylkays, "tuntematon kentta"):
            lk.kirjaa("nmap", 1.0, salasana="x")
        self.assertFalse(os.path.exists(self.loki))
        lk.kirjaa("nmap", 1.0, huom="ok")  # vastakoe
        self.assertEqual(len(self.rivit()), 1)

    def test_itse_asetettu_kentta_hylataan(self):
        lk = al.Ajoloki(self.loki, "ajo-1")
        for k in ("aikaleima", "ajo_id", "vuoro"):
            with self.assertRaisesRegex(al.Hylkays, "asettaa loki itse"):
                lk.kirjaa("nmap", 1.0, **{k: 5})
        lk.kirjaa("nmap", 1.0)
        self.assertEqual(self.rivit()[0]["vuoro"], 1)

    def test_virheellinen_ajo_id_hylataan(self):
        for huono in ("", "a b", "../x", "a" * 65, None):
            with self.assertRaises(al.Hylkays):
                al.Ajoloki(self.loki, huono)
        al.Ajoloki(self.loki, "ajo_2026-12-11.1")

    def test_tyyppivirheet_hylataan(self):
        lk = al.Ajoloki(self.loki, "ajo-1")
        huonot = [
            ("nmap", -1, {}), ("nmap", float("nan"), {}), ("nmap", "1", {}), ("nmap", True, {}),
            ("", 1, {}), ("nmap ls", 1, {}),
            ("nmap", 1, {"rc": "0"}), ("nmap", 1, {"rc": True}),
            ("nmap", 1, {"tokenit_sisaan": -1}), ("nmap", 1, {"tokenit_ulos": 1.5}),
            ("nmap", 1, {"kulu_usd": -0.1}), ("nmap", 1, {"kulu_usd": float("inf")}),
            ("nmap", 1, {"kohde": 5}), ("nmap", 1, {"malli": ["x"]}),
        ]
        for tyokalu, kesto, kentat in huonot:
            with self.assertRaises(al.Hylkays, msg=repr((tyokalu, kesto, kentat))):
                lk.kirjaa(tyokalu, kesto, **kentat)
        self.assertFalse(os.path.exists(self.loki))
        lk.kirjaa("nmap", 0, rc=-9, tokenit_sisaan=0, tokenit_ulos=0, kulu_usd=0, kohde="x", malli="m")
        self.assertEqual(len(self.rivit()), 1)

    def test_aakkoset_kirjoitetaan_ascii_muodossa(self):
        al.Ajoloki(self.loki, "ajo-1").kirjaa("nmap", 1, huom="p\u00e4\u00e4tt\u00f6")
        self.assertEqual(self.rivit()[0]["huom"], "p\u00e4\u00e4tt\u00f6")


class TestSymlinkki(Pohja):
    def test_lokin_symlinkkia_ei_seurata(self):
        # Tarkastajan loydos (#598): os.open ilman O_NOFOLLOW-lippua seurasi symlinkkia, joten rootina
        # ajettaessa riveja olisi voinut lisata mihin tahansa tiedostoon.
        kohde = os.path.join(self.tmp.name, "muu.txt")
        with open(kohde, "w") as f:
            f.write("koskematon\n")
        os.symlink(kohde, self.loki)
        with self.assertRaises(OSError):
            al.Ajoloki(self.loki, "ajo-1").kirjaa("nmap", 0.1)
        with open(kohde) as f:
            self.assertEqual(f.read(), "koskematon\n")

    def test_vastakoe_tavallinen_tiedosto_kirjoittuu(self):
        al.Ajoloki(self.loki, "ajo-1").kirjaa("nmap", 0.1)
        self.assertEqual(len(self.rivit()), 1)


class TestSalaisuudet(Pohja):
    def test_url_kayttajatieto_ja_otsakkeet_poistetaan_ennen_kirjoitusta(self):
        lk = al.Ajoloki(self.loki, "ajo-1")
        lk.kirjaa("curl", 0.4,
                  kohde="https://admin:Salainen123@juice.local:3000/rest/user?q=1",
                  huom='curl -H "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc" -H "Cookie: token=abc123" '
                       "Proxy-Authorization: Basic dXNlcjpwYXNz\nx-api-key=k-998877665544 ftp://u@h/")
        with open(self.loki, encoding="ascii") as f:
            raaka = f.read()
        for salainen in ("Salainen123", "admin:", "eyJhbGciOiJIUzI1NiJ9", "abc123", "dXNlcjpwYXNz",
                         "k-998877665544", "ftp://u@"):
            self.assertNotIn(salainen, raaka)
        r = self.rivit()[0]
        self.assertEqual(r["kohde"], "https://[poistettu]@juice.local:3000/rest/user?q=1")
        self.assertIn("Authorization: [poistettu]", r["huom"])

    def test_ohitusyritykset_suodatetaan(self):
        tapaukset = {
            'Authorization: "salainen1"': "salainen1",
            "authorization='salainen2'": "salainen2",
            '{"Authorization": "salainen3"}': "salainen3",
            "https://user:p@salainen4@host/x": "salainen4",
            "https://u:a#salainen5?c@host/": "salainen5",
            "user:salainen6@host": "salainen6",
            "//user:salainen7@host/": "salainen7",
            "x_authorization: salainen8": "salainen8",
            "api_key=salainen9": "salainen9",
            "PRIVATE-TOKEN: salainen10": "salainen10",
            "password=salainen11": "salainen11",
        }
        for teksti, salainen in tapaukset.items():
            self.assertNotIn(salainen, al.suodata(teksti), teksti)

    def test_malli_kentta_suodatetaan(self):
        al.Ajoloki(self.loki, "ajo-1").kirjaa("nmap", 1, malli="https://u:salainen@h/")
        self.assertEqual(self.rivit()[0]["malli"], "https://[poistettu]@h/")

    def test_vastakoe_tavallinen_teksti_sailyy(self):
        for teksti in ("GET https://juice.local:3000/rest/products?q=apple rc=0 user@example.com",
                       "http://h/a?email=a@b.c", "juice.local:3000 klo 10:00:01", "malli qwen-coder"):
            self.assertEqual(al.suodata(teksti), teksti)

    def test_pitka_teksti_katkaistaan(self):
        self.assertEqual(len(al.suodata("x" * 5000)), al.MAX_TEKSTI)


class TestPysaytys(Pohja):
    def test_jatketaanko_ja_pysayta(self):
        p = os.path.join(self.tmp.name, "SEIS")
        self.assertTrue(al.jatketaanko(p))
        self.assertTrue(al.pysayta(p, "testi"))
        self.assertFalse(al.jatketaanko(p))
        self.assertFalse(al.pysayta(p))  # toinen kerta ei muuta tiedostoa

    def test_rikkinainen_symlinkki_pysayttaa(self):
        p = os.path.join(self.tmp.name, "SEIS")
        os.symlink(os.path.join(self.tmp.name, "ei-ole"), p)
        self.assertFalse(al.jatketaanko(p))

    def test_tilaa_ei_voi_tarkistaa_pysayttaa(self):
        # Tarkastajan loydos (#598): os.path.lexists palautti False myos EACCES-tilanteessa, jolloin kytkin
        # paasti ajon jatkumaan (fail-open). Nyt vain "tiedostoa ei ole" (FileNotFoundError) jatkaa.
        p = os.path.join(self.tmp.name, "SEIS")
        for virhe in (PermissionError(13, "estetty"), OSError(5, "io"), ValueError("nul")):
            with mock.patch.object(al.os, "lstat", side_effect=virhe):
                self.assertFalse(al.jatketaanko(p), type(virhe).__name__)
                rc, tulos = self.cli("tarkista", p)
            self.assertEqual((rc, tulos["tila"]), (2, "pysaytetty"))
            self.assertIn(type(virhe).__name__, tulos["syy"])
        # Vastakoe: puuttuva tiedosto jatkaa edelleen.
        with mock.patch.object(al.os, "lstat", side_effect=FileNotFoundError(2, "ei ole")):
            self.assertTrue(al.jatketaanko(p))

    def test_tyhja_polku_tai_puuttuva_hakemisto_pysayttaa(self):
        # Riippumaton tarkastus 12.12.: tyhja polku (asettamaton "$SEIS") ja polku, jonka hakemistoa ei ole,
        # jatkoivat ajoa, vaikka pysaytystiedostoa ei voisi koskaan luoda niihin.
        for p in ("", os.path.join(self.tmp.name, "ei-ole", "SEIS")):
            self.assertFalse(al.jatketaanko(p), repr(p))
            rc, tulos = self.cli("tarkista", p)
            self.assertEqual((rc, tulos["tila"]), (2, "pysaytetty"), repr(p))
        # Vastakoe: olemassa olevan hakemiston puuttuva tiedosto jatkaa.
        self.assertTrue(al.jatketaanko(os.path.join(self.tmp.name, "SEIS")))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ohittaa hakemiston oikeudet")
    def test_estetty_hakemisto_pysayttaa_oikeasti(self):
        d = os.path.join(self.tmp.name, "lukittu")
        os.mkdir(d)
        os.chmod(d, 0)
        self.addCleanup(os.chmod, d, 0o700)
        self.assertFalse(al.jatketaanko(os.path.join(d, "SEIS")))

    def test_cli_tarkista_rc(self):
        p = os.path.join(self.tmp.name, "SEIS")
        self.assertEqual(self.cli("tarkista", p), (0, {"tila": "jatketaan"}))
        self.assertEqual(self.cli("pysayta", p, "Tony")[0], 0)
        self.assertEqual(self.cli("tarkista", p), (2, {"tila": "pysaytetty"}))

    def test_cli_vaara_kaytto_on_rc2(self):
        for argv in ((), ("tarkista",), ("tuntematon", "x"), ("yhteenveto",)):
            rc, tulos = self.cli(*argv)
            self.assertEqual((rc, tulos["tila"]), (2, "hylatty"))


class TestYhteenveto(Pohja):
    def tee_loki(self):
        lk = al.Ajoloki(self.loki, "ajo-1", kello=Kello())
        lk.kirjaa("nmap", 2.0, rc=0, kulu_usd=0.01, tokenit_sisaan=100, tokenit_ulos=10)
        lk.kirjaa("curl", 0.5, rc=7, kulu_usd=None, tokenit_sisaan=50, tokenit_ulos=5)
        lk.kirjaa("curl", 1.5, rc=0, kulu_usd=0.02)

    def test_summat(self):
        self.tee_loki()
        y = al.yhteenveto(self.loki)
        self.assertEqual(y["vuorot"], 3)
        self.assertEqual(y["kesto_s_summa"], 4.0)
        self.assertEqual(y["seinakello_s"], 2.0)
        self.assertEqual(y["kulu_usd_summa"], 0.03)
        self.assertEqual((y["kulu_tiedossa_vuoroja"], y["kulu_null_vuoroja"]), (2, 1))
        self.assertEqual((y["tokenit_sisaan"], y["tokenit_ulos"]), (150, 15))
        self.assertEqual(y["rc_ei_nolla"], 1)
        self.assertEqual(y["tyokalut"], {"curl": 2, "nmap": 1})

    def test_tyhja_loki(self):
        self.kirjoita_raaka("")
        y = al.yhteenveto(self.loki)
        self.assertEqual((y["vuorot"], y["kulu_usd_summa"]), (0, None))

    def test_pelkat_null_kulut_eivat_ole_nolla(self):
        lk = al.Ajoloki(self.loki, "ajo-1")
        lk.kirjaa("a", 1)
        lk.kirjaa("b", 1)
        y = al.yhteenveto(self.loki)
        self.assertEqual((y["kulu_usd_summa"], y["kulu_null_vuoroja"]), (None, 2))

    def hylkaa(self, lisays, syy):
        self.tee_loki()
        with open(self.loki, "a", encoding="utf-8") as f:
            f.write(lisays)
        with self.assertRaisesRegex(al.Hylkays, syy):
            al.yhteenveto(self.loki)
        rc, tulos = self.cli("yhteenveto", self.loki)
        self.assertEqual((rc, tulos["tila"]), (2, "hylatty"))
        self.assertNotIn("Traceback", tulos["syy"])

    def kelvollinen(self, **muutos):
        d = {k: None for k in al.KENTAT}
        d.update(aikaleima="2026-12-11T10:00:09.000000Z", ajo_id="ajo-1", vuoro=4, tyokalu="nmap", kesto_s=1)
        d.update(muutos)
        return json.dumps(d) + "\n"

    def test_vastakoe_kelvollinen_lisarivi(self):
        self.tee_loki()
        with open(self.loki, "a", encoding="utf-8") as f:
            f.write(self.kelvollinen())
        self.assertEqual(self.cli("yhteenveto", self.loki)[0], 0)

    def test_rikkinainen_json(self):
        self.hylkaa('{"aikaleima": "2026-12\n', r"rivi 4: rikkinainen JSON")

    def test_tyhja_rivi_keskella(self):
        self.hylkaa("\n" + self.kelvollinen(), r"rivi 4: tyhja rivi")

    def test_tuntematon_kentta_rivilla(self):
        self.hylkaa(self.kelvollinen(salasana="x"), r"rivi 4: tuntematon kentta")

    def test_puuttuva_kentta(self):
        d = json.loads(self.kelvollinen())
        del d["kulu_usd"]
        self.hylkaa(json.dumps(d) + "\n", r"rivi 4: kentta puuttuu")

    def test_vuoro_toistuu(self):
        self.hylkaa(self.kelvollinen(vuoro=2), r"rivi 4: vuoro 2 toistuu")

    def test_vaara_aikaleima(self):
        self.hylkaa(self.kelvollinen(aikaleima="2026-12-11 10:00:09"), r"rivi 4: aikaleima")

    def test_negatiivinen_kulu(self):
        self.hylkaa(self.kelvollinen(kulu_usd=-1), r"rivi 4: kulu_usd")

    def test_valtava_luku(self):
        self.hylkaa(self.kelvollinen(kesto_s=10 ** 400), r"rivi 4: kesto_s")

    def test_valtava_luku_api(self):
        with self.assertRaisesRegex(al.Hylkays, "kesto_s"):
            al.Ajoloki(self.loki, "ajo-1").kirjaa("nmap", 10 ** 400)

    def test_syva_sisakkaisyys_ei_kaada_konstruktoria(self):
        # Tarkastajan loydos (#598): _viimeisin_vuoro sieppasi vain ValueErrorin, joten syvasti sisakkainen
        # rivi kaatoi Ajoloki-konstruktorin RecursionErroriin. Rikkinainen rivi ohitetaan kuten muutkin.
        self.kirjoita_raaka("[" * 100000 + "\n")
        lk = al.Ajoloki(self.loki, "ajo-1")
        self.assertEqual(lk.vuoro, 0)
        self.assertEqual(lk.kirjaa("nmap", 0.1)["vuoro"], 1)

    def test_syva_sisakkaisyys(self):
        self.hylkaa("[" * 100000 + "\n", r"rivi 4: rikkinainen JSON \(RecursionError\)")

    def test_ei_objekti(self):
        self.hylkaa("[1, 2]\n", r"rivi 4: rivi ei ole objekti")

    def test_puuttuva_tiedosto(self):
        with self.assertRaisesRegex(al.Hylkays, "lokia ei voi lukea \\(FileNotFoundError\\)"):
            al.yhteenveto(os.path.join(self.tmp.name, "ei-ole.jsonl"))


class TestKomentorivi(Pohja):
    def test_moduuli_ajettavissa(self):
        al.Ajoloki(self.loki, "ajo-1").kirjaa("nmap", 1.25, kulu_usd=0.5)
        p = subprocess.run([sys.executable, "-m", "punainen.ajoloki", "yhteenveto", self.loki],
                           cwd=JUURI, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        y = json.loads(p.stdout)
        self.assertEqual((y["vuorot"], y["kesto_s_summa"], y["kulu_usd_summa"]), (1, 1.25, 0.5))


if __name__ == "__main__":
    unittest.main()
