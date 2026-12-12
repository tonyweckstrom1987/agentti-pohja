"""Testit: punainen/varjo_siirto.py (Punainen -> Varjo -luettelo ja tarkistus) oikeilla tilapaishakemistoilla."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

from punainen import varjo_siirto as vs

JUURI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Pohja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = os.path.realpath(self.tmp.name)
        self.lahde = os.path.join(self.d, "lahde", "porttiskanneri")
        os.makedirs(os.path.join(self.lahde, "apu"))
        self.kirjoita(self.lahde, "tyokalu.py", "def aja(syote, tyokansio):\n    return {}\n")
        self.kirjoita(self.lahde, "tyokalu.json", '{"kuvaus": "testi"}\n')
        self.kirjoita(self.lahde, "apu/jasennin.py", "X = 1\n")

    def kirjoita(self, juuri, suht, sisalto):
        polku = os.path.join(juuri, suht)
        os.makedirs(os.path.dirname(polku), exist_ok=True)
        tila = "wb" if isinstance(sisalto, bytes) else "w"
        with open(polku, tila) as f:
            f.write(sisalto)
        return polku

    def aja(self, *argit):
        ulos, virhe = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(ulos), contextlib.redirect_stderr(virhe):
            rc = vs.main(list(argit))
        return rc, ulos.getvalue(), virhe.getvalue()

    def luettelo_tiedostoon(self):
        polku = os.path.join(self.d, "luettelo.json")
        rc, ulos, _ = self.aja("luettelo", self.lahde, "--ulos", polku)
        self.assertEqual(rc, 0, ulos)
        return polku

    def kopioi(self):
        """Tonyn kopiointi luettelon perusteella (testissa: samat tiedostot uuteen hakemistoon)."""
        kohde = os.path.join(self.d, "varjo", "porttiskanneri")
        with open(os.path.join(self.d, "luettelo.json")) as f:
            for rivi in json.load(f)["tiedostot"]:
                with open(os.path.join(self.lahde, rivi["polku"]), "rb") as g:
                    self.kirjoita(kohde, rivi["polku"], g.read())
        return kohde


class TestLuettelo(Pohja):
    def test_sallittu_tyokalu(self):
        rc, ulos, virhe = self.aja("luettelo", self.lahde)
        self.assertEqual(rc, 0, virhe)
        data = json.loads(ulos)
        self.assertEqual(data["suunta"], "punainen->varjo")
        self.assertEqual([r["polku"] for r in data["tiedostot"]], ["tyokalu.json", "tyokalu.py", "apu/jasennin.py"])
        import hashlib
        odotettu = hashlib.sha256(b"X = 1\n").hexdigest()
        self.assertEqual(data["tiedostot"][2], {"polku": "apu/jasennin.py", "koko": 6, "sha256": odotettu})

    def test_symlinkki_lahteen_sisalla_hylataan(self):
        os.symlink("tyokalu.py", os.path.join(self.lahde, "linkki.py"))
        rc, ulos, virhe = self.aja("luettelo", self.lahde)
        self.assertEqual(rc, 2)
        self.assertEqual(ulos, "")
        self.assertIn("linkki.py: symlinkki", virhe)

    def test_polku_ulos_lahteesta_hylataan(self):
        ulkona = self.kirjoita(self.d, "muualla/salainen.txt", "x")
        os.symlink(os.path.dirname(ulkona), os.path.join(self.lahde, "ulos"))
        rc, _, virhe = self.aja("luettelo", self.lahde)
        self.assertEqual(rc, 2)
        self.assertIn("ulos: symlinkki osoittaa lahteen ulkopuolelle", virhe)

    def test_lahde_itse_symlinkki_hylataan(self):
        linkki = os.path.join(self.d, "lahdelinkki")
        os.symlink(self.lahde, linkki)
        rc, _, virhe = self.aja("luettelo", linkki)
        self.assertEqual(rc, 2)
        self.assertIn("hakemisto on symlinkki", virhe)

    def test_datatiedostot_ja_piilotiedosto_hylataan_kaikki_syyt_listataan(self):
        for suht in ("ajot.jsonl", "loki/ajo.log", "tila.db", "x.sqlite", "muisti/a.md", "tulokset/t.txt",
                     "ajoloki.txt", "istunto1.py", ".env", ".piilo.py"):
            self.kirjoita(self.lahde, suht, "data\n")
        rc, _, virhe = self.aja("luettelo", self.lahde)
        self.assertEqual(rc, 2)
        for odotettu in ("ajot.jsonl: paate viittaa dataan (.jsonl)", "loki/ajo.log: paate viittaa dataan (.log)",
                         "tila.db: paate", "x.sqlite: paate", "muisti: nimi viittaa dataan (muisti)",
                         "tulokset: nimi viittaa dataan (tulokset)", "ajoloki.txt: nimi viittaa dataan (ajoloki)",
                         "istunto1.py: nimi viittaa dataan (istunto)", ".env: piilotiedosto",
                         ".piilo.py: piilotiedosto"):
            self.assertIn(odotettu, virhe)

    def test_yli_kokorajan_hylataan(self):
        self.kirjoita(self.lahde, "iso.bin", b"\0" * (vs.MAX_TIEDOSTO + 1))
        rc, _, virhe = self.aja("luettelo", self.lahde)
        self.assertEqual(rc, 2)
        self.assertIn("iso.bin: yli kokorajan", virhe)

    def test_yhteiskoko_yli_rajan_hylataan(self):
        for i in range(vs.MAX_YHTEENSA // vs.MAX_TIEDOSTO + 1):
            self.kirjoita(self.lahde, "osa%02d.bin" % i, b"a" * vs.MAX_TIEDOSTO)
        rc, _, virhe = self.aja("luettelo", self.lahde)
        self.assertEqual(rc, 2)
        self.assertIn("yhteensa yli kokorajan", virhe)

    def test_kovalinkki_hylataan(self):
        ulkona = self.kirjoita(self.d, "muualla/x.py", "y\n")
        os.link(ulkona, os.path.join(self.lahde, "kova.py"))
        rc, _, virhe = self.aja("luettelo", self.lahde)
        self.assertEqual(rc, 2)
        self.assertIn("kova.py: kovalinkki", virhe)

    def test_fifo_hylataan(self):
        os.mkfifo(os.path.join(self.lahde, "putki"))
        rc, _, virhe = self.aja("luettelo", self.lahde)
        self.assertEqual(rc, 2)
        self.assertIn("putki: ei tavallinen tiedosto", virhe)

    def test_tyhja_lahde_hylataan(self):
        tyhja = os.path.join(self.d, "tyhja")
        os.mkdir(tyhja)
        rc, _, virhe = self.aja("luettelo", tyhja)
        self.assertEqual(rc, 2)
        self.assertIn("ei ole tiedostoja", virhe)

    def test_ulos_lahteeseen_hylataan_eika_lahteeseen_kirjoiteta(self):
        ennen = sorted(os.listdir(self.lahde))
        rc, _, virhe = self.aja("luettelo", self.lahde, "--ulos", os.path.join(self.lahde, "luettelo.json"))
        self.assertEqual(rc, 2)
        self.assertIn("lahteeseen ei kirjoiteta", virhe)
        self.assertEqual(sorted(os.listdir(self.lahde)), ennen)

    def test_ulos_symlinkkiin_ei_kirjoiteta(self):
        uhri = self.kirjoita(self.d, "uhri.txt", "alkuperainen")
        linkki = os.path.join(self.d, "luettelo.json")
        os.symlink(uhri, linkki)
        rc, _, virhe = self.aja("luettelo", self.lahde, "--ulos", linkki)
        self.assertEqual(rc, 2)
        self.assertIn("VIRHE: OSError", virhe)
        with open(uhri) as f:
            self.assertEqual(f.read(), "alkuperainen")


class TestTarkista(Pohja):
    def test_kopio_vastaa_luetteloa(self):
        luettelo = self.luettelo_tiedostoon()
        kohde = self.kopioi()
        rc, ulos, _ = self.aja("tarkista", kohde, luettelo)
        self.assertEqual(rc, 0)
        self.assertIn("OK kohde vastaa luetteloa", ulos)

    def test_muuttunut_tiedosto_kohteessa(self):
        luettelo = self.luettelo_tiedostoon()
        kohde = self.kopioi()
        self.kirjoita(kohde, "apu/jasennin.py", "X = 2\n")     # sama koko, eri sisalto
        rc, ulos, _ = self.aja("tarkista", kohde, luettelo)
        self.assertEqual(rc, 1)
        self.assertIn("MUUTTUNUT apu/jasennin.py", ulos)

    def test_ylimaarainen_datatiedosto_kohteessa(self):
        luettelo = self.luettelo_tiedostoon()
        kohde = self.kopioi()
        self.kirjoita(kohde, "muisti/ajoloki.jsonl", "{}\n")
        rc, ulos, _ = self.aja("tarkista", kohde, luettelo)
        self.assertEqual(rc, 1)
        self.assertIn("YLIMAARAINEN muisti/ajoloki.jsonl", ulos)

    def test_puuttuva_tiedosto_ja_symlinkki_kohteessa(self):
        luettelo = self.luettelo_tiedostoon()
        kohde = self.kopioi()
        os.remove(os.path.join(kohde, "tyokalu.json"))
        os.symlink("tyokalu.py", os.path.join(kohde, "tyokalu.json"))
        rc, ulos, _ = self.aja("tarkista", kohde, luettelo)
        self.assertEqual(rc, 1)
        self.assertIn("SYMLINKKI tyokalu.json", ulos)
        self.assertIn("PUUTTUU tyokalu.json", ulos)

    def test_luettelon_polku_ulos_hylataan(self):
        kohde = os.path.join(self.d, "varjo")
        os.makedirs(kohde)
        for paha in ("../ulos.py", "/etc/passwd", "a/../../b.py", "muisti/x.md"):
            luettelo = self.kirjoita(self.d, "paha.json", json.dumps({
                "versio": 1, "suunta": "punainen->varjo",
                "tiedostot": [{"polku": paha, "koko": 1, "sha256": "0" * 64}]}))
            rc, ulos, virhe = self.aja("tarkista", kohde, luettelo)
            self.assertEqual(rc, 2, paha)
            self.assertIn("HYLATTY", virhe)

    def test_vaara_suunta_hylataan(self):
        os.makedirs(os.path.join(self.d, "varjo"))
        luettelo = self.kirjoita(self.d, "takaisin.json", json.dumps(
            {"versio": 1, "suunta": "varjo->punainen", "tiedostot": []}))
        rc, _, virhe = self.aja("tarkista", os.path.join(self.d, "varjo"), luettelo)
        self.assertEqual(rc, 2)
        self.assertIn("suunta ei kelpaa", virhe)

    def test_rikkinainen_luettelo_vain_tyypin_nimi(self):
        os.makedirs(os.path.join(self.d, "varjo"))
        luettelo = self.kirjoita(self.d, "rikki.json", "{ei json")
        rc, _, virhe = self.aja("tarkista", os.path.join(self.d, "varjo"), luettelo)
        self.assertEqual(rc, 2)
        self.assertIn("JSONDecodeError", virhe)
        self.assertNotIn("ei json", virhe)


class TestKomentorivi(Pohja):
    def test_moduulina_ajettuna(self):
        polku = os.path.join(self.d, "l.json")
        p = subprocess.run([sys.executable, "-m", "punainen.varjo_siirto", "luettelo", self.lahde, "--ulos", polku],
                           cwd=JUURI, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        p = subprocess.run([sys.executable, "-m", "punainen.varjo_siirto", "tarkista", self.lahde, polku],
                           cwd=JUURI, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
