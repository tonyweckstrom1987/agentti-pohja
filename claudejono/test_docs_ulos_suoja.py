"""docs-ulos: ohjauspolut eivat ole agentin kirjoitettavissa, eika repoon committoitu linkki vie kirjoitusta repon ulkopuolelle."""
import os
import tempfile
import unittest
from pathlib import Path

from claudejono import ajuri


class Ohjauspolut(unittest.TestCase):
    def test_virhe_ohjauspolku_ei_kelpaa(self):
        for p in ("claude-jono/varjo/tehtavat/uusi.md", "claude-jono/varjo/tulokset.txt",
                  "claude-jono/yllapito/tehtavat/lue-jotain.md", "claude-jono/yllapito/muutokset/x/muutos.json",
                  "claude-jono/yllapito/muutokset/jatka.txt", "claude-jono/yllapito/jatka.txt",
                  "claude-jono/laatu/pyynto.txt", "claude-jono/laatu/vastaus.txt",
                  "claude-jono/pohdinta-vastaukset.md", "claude-jono/faktat.md",
                  "claude-jono/valitavoitteet.md", "claude-jono/palaute.md",
                  "claude-jono/valvonta/kuitatut.txt", "claude-jono/valvonta/halytykset.txt",
                  "claude-jono/valvonta/halytyspeili-asennettu.txt", "claude-jono/valvonta/tila.json",
                  "claude-jono/fable/LUEMINUT.md"):
            self.assertFalse(ajuri.vapaa_docs_polku(p), p)
            self.assertFalse(ajuri.sallittu_polku(p), p)

    def test_virhe_varjon_heratys_ja_vastaustiedostot_eivat_kelpaa(self):
        # Tarkastus 25.12.2026 (fable/70, loydos 1): jonon agentti ei saa herattaa Varjoa eika vaarentaa sen tilariveja.
        for p in ("claude-jono/varjo/heratys.txt", "claude-jono/varjo/heratykset.txt",
                  "claude-jono/varjo/vastaukset.txt"):
            self.assertFalse(ajuri.vapaa_docs_polku(p), p)
            self.assertFalse(ajuri.sallittu_polku(p), p)

    def test_tunnettu_tavalliset_polut_kelpaavat_yha(self):
        for p in ("claude-jono/suunnitelmat/x.md", "claude-jono/varjo/ehdotetut/ctf-40.md", "claude-jono/varjo/tarkistukset/a.md",
                  "claude-jono/yllapito/2026-12-22-lista.csv", "claude-jono/laatu/vertailu.md", "claude-jono/tulostaulu.md",
                  "claude-jono/to-haku/seuranta.md", "claude-jono/skriptit/x/ohje.sh.txt", "koulu/a.md",
                  "claude-jono/fable/82-raportti.md", "claude-jono/valvontaraportti.md"):
            self.assertTrue(ajuri.vapaa_docs_polku(p), p)

    def test_ohjauspolut_ovat_jonon_alla(self):
        for p in ajuri.OHJAUSPOLUT:
            self.assertTrue(p.startswith(ajuri.JONO + "/"), p)


class Pohja:
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.repo = self.t / "docs"
        self.ulkona = self.t / "ulkona"
        self.kaista = self.t / "kaista"
        (self.repo / "claude-jono").mkdir(parents=True)
        self.ulkona.mkdir()

    def kirjoita(self, suht, teksti="x"):
        p = self.kaista / ajuri.DOCS_ULOS / suht
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(teksti, encoding="utf-8")

    def poimi(self):
        ohitetut = []
        kopioidut = ajuri.poimi_docs_ulos(self.kaista, self.repo, {}, ohitetut=ohitetut)
        return [str(k.relative_to(self.repo)) for k in kopioidut], ohitetut



class LinkkiRepossa(Pohja, unittest.TestCase):
    def test_virhe_hakemistolinkki_repossa_ei_vie_ulos(self):
        os.symlink(self.ulkona, self.repo / "claude-jono" / "linkki")
        self.kirjoita("claude-jono/linkki/a.md")
        self.kirjoita("claude-jono/linkki/ali/b.md")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, [])
        self.assertEqual(os.listdir(self.ulkona), [])          # ei tiedostoa eika mkdir:n luomaa alihakemistoa
        self.assertEqual(sorted(p for p, _ in ohitetut), ["claude-jono/linkki/a.md", "claude-jono/linkki/ali/b.md"])

    def test_virhe_tiedostolinkki_kohteena(self):
        (self.ulkona / "salainen.md").write_text("alkuperainen", encoding="utf-8")
        os.symlink(self.ulkona / "salainen.md", self.repo / "claude-jono" / "a.md")
        self.kirjoita("claude-jono/a.md", "uusi")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, [])
        self.assertEqual((self.ulkona / "salainen.md").read_text(encoding="utf-8"), "alkuperainen")
        self.assertEqual(ohitetut, [("claude-jono/a.md", "kohde on symlinkki")])

    def test_tunnettu_tavallinen_kirjoitus_toimii(self):
        self.kirjoita("claude-jono/suunnitelmat/uusi/a.md", "sisalto")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, ["claude-jono/suunnitelmat/uusi/a.md"])
        self.assertEqual(ohitetut, [])
        self.assertEqual((self.repo / "claude-jono/suunnitelmat/uusi/a.md").read_text(encoding="utf-8"), "sisalto")

    def test_ohjauspolku_ohitetaan_ja_kerrotaan(self):
        self.kirjoita("claude-jono/varjo/tehtavat/uusi.md")
        self.kirjoita("claude-jono/faktat.md")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, [])
        self.assertEqual(sorted(p for p, _ in ohitetut), ["claude-jono/faktat.md", "claude-jono/varjo/tehtavat/uusi.md"])
        self.assertFalse((self.repo / "claude-jono/faktat.md").exists())



class SkriptitVainLisays(Pohja, unittest.TestCase):
    """Tehtava 72: kansioon skriptit/ saa lisata, mutta olemassa olevaa tiedostoa ei muuteta (skripti ja sen tiiviste samassa kansiossa)."""

    def vanha(self, suht, teksti):
        p = self.repo / suht
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(teksti, encoding="utf-8")
        return p

    def test_tunnettu_uusi_tiedosto_ja_uusi_kansio_kelpaavat(self):
        self.vanha("claude-jono/skriptit/vanha/asenna.sh.txt", "vanha")
        self.kirjoita("claude-jono/skriptit/uusi-paketti/asenna.sh.txt", "echo uusi")
        self.kirjoita("claude-jono/skriptit/uusi-paketti/SHA256SUMS.txt", "abc  asenna.sh.txt")
        self.kirjoita("claude-jono/skriptit/vanha/asenna-v2.sh.txt", "echo v2")      # uusi nimi olemassa olevaan kansioon
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(sorted(kopioidut), ["claude-jono/skriptit/uusi-paketti/SHA256SUMS.txt",
                                             "claude-jono/skriptit/uusi-paketti/asenna.sh.txt", "claude-jono/skriptit/vanha/asenna-v2.sh.txt"])
        self.assertEqual(ohitetut, [])

    def test_virhe_olemassa_olevan_ylikirjoitus_hylataan(self):
        skripti = self.vanha("claude-jono/skriptit/paketti/asenna.sh.txt", "echo tarkastettu")
        summat = self.vanha("claude-jono/skriptit/paketti/SHA256SUMS.txt", "aaa  asenna.sh.txt")
        ohje = self.vanha("claude-jono/skriptit/paketti/LUEMINUT.md", "aja asenna")
        self.kirjoita("claude-jono/skriptit/paketti/asenna.sh.txt", "echo vaihdettu")
        self.kirjoita("claude-jono/skriptit/paketti/SHA256SUMS.txt", "bbb  asenna.sh.txt")
        self.kirjoita("claude-jono/skriptit/paketti/LUEMINUT.md", "aja jotain muuta")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, [])
        self.assertEqual(skripti.read_text(encoding="utf-8"), "echo tarkastettu")
        self.assertEqual(summat.read_text(encoding="utf-8"), "aaa  asenna.sh.txt")
        self.assertEqual(ohje.read_text(encoding="utf-8"), "aja asenna")
        self.assertEqual(sorted(p for p, _ in ohitetut), ["claude-jono/skriptit/paketti/LUEMINUT.md",
                                                          "claude-jono/skriptit/paketti/SHA256SUMS.txt", "claude-jono/skriptit/paketti/asenna.sh.txt"])
        for _, syy in ohitetut:
            self.assertIn("vain uudet tiedostot", syy)
        self.assertIn("KESKEN", ajuri.docs_ohitus_huom(ohitetut))                   # tulos ei jaa tilaan VALMIS

    def test_virhe_tyhja_tiedosto_ja_hakemisto_kohteena(self):
        tyhja = self.vanha("claude-jono/skriptit/paketti/tyhja.txt", "")
        (self.repo / "claude-jono/skriptit/paketti/kansio.txt").mkdir()
        self.kirjoita("claude-jono/skriptit/paketti/tyhja.txt", "sisaltoa")
        self.kirjoita("claude-jono/skriptit/paketti/kansio.txt", "sisaltoa")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, [])
        self.assertEqual(tyhja.read_text(encoding="utf-8"), "")
        self.assertEqual(len(ohitetut), 2)

    def test_tunnettu_sama_sisalto_ei_ole_muutos(self):
        self.vanha("claude-jono/skriptit/paketti/asenna.sh.txt", "echo sama")
        self.kirjoita("claude-jono/skriptit/paketti/asenna.sh.txt", "echo sama")
        self.kirjoita("claude-jono/skriptit/paketti/lisa.md", "uusi")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, ["claude-jono/skriptit/paketti/lisa.md"])
        self.assertEqual(ohitetut, [])

    def test_tunnettu_muualla_ylikirjoitus_toimii_kuten_ennen(self):
        vanha = self.vanha("claude-jono/suunnitelmat/a.md", "vanha")
        self.vanha("claude-jono/skriptit-muistio.md", "vanha")                      # ei ole kansion skriptit/ alla
        self.kirjoita("claude-jono/suunnitelmat/a.md", "uusi")
        self.kirjoita("claude-jono/skriptit-muistio.md", "uusi")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(sorted(kopioidut), ["claude-jono/skriptit-muistio.md", "claude-jono/suunnitelmat/a.md"])
        self.assertEqual(vanha.read_text(encoding="utf-8"), "uusi")
        self.assertEqual(ohitetut, [])

    def test_virhe_hakemisto_tiedoston_tilalle_ei_keskeyta_muita(self):
        """Tarkastus, loydos 3: yksi mahdoton polku keskeytti koko poiminnan ja jatti aiemmat tiedostot tyopuuhun ilman commitia."""
        self.vanha("claude-jono/skriptit/p/asenna.sh.txt", "echo a")
        self.kirjoita("claude-jono/skriptit/p/asenna.sh.txt/x.md", "x")
        self.kirjoita("claude-jono/skriptit/q/uusi.md", "uusi")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, ["claude-jono/skriptit/q/uusi.md"])
        self.assertEqual([p for p, _ in ohitetut], ["claude-jono/skriptit/p/asenna.sh.txt/x.md"])

    def test_vain_lisays_polut_ovat_jonon_alla_ja_paattyvat_kauttaviivaan(self):
        for p in ajuri.VAIN_LISAYS:
            self.assertTrue(p.startswith(ajuri.JONO + "/") and p.endswith("/"), p)



class SkriptitVainLisaysGitissa(Pohja, unittest.TestCase):
    """Oikeassa docs-repossa ratkaisee HEAD-commit, ei tyopuu (tarkastus, loydokset 1 ja 2)."""

    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        p = self.repo / "claude-jono/skriptit/paketti/asenna.sh.txt"
        p.parent.mkdir(parents=True)
        p.write_text("echo tarkastettu", encoding="utf-8")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "alku")
        self.skripti = p

    def git(self, *a):
        import subprocess
        return subprocess.run(["git", "-C", str(self.repo)] + list(a), check=True, capture_output=True)

    def test_virhe_seurattu_tiedosto_ei_muutu(self):
        self.kirjoita("claude-jono/skriptit/paketti/asenna.sh.txt", "echo vaihdettu")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, [])
        self.assertEqual([p for p, _ in ohitetut], ["claude-jono/skriptit/paketti/asenna.sh.txt"])
        self.assertEqual(self.skripti.read_text(encoding="utf-8"), "echo tarkastettu")

    def test_virhe_tyopuusta_poistettu_seurattu_tiedosto_ei_ole_uusi(self):
        self.skripti.unlink()                                   # poistettu tyopuusta, yha commitissa
        self.kirjoita("claude-jono/skriptit/paketti/asenna.sh.txt", "echo vaihdettu")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, [])
        self.assertEqual(len(ohitetut), 1)
        self.assertFalse(self.skripti.exists())

    def test_tunnettu_tyopuuhun_jaanyt_seuraamaton_tiedosto_ei_lukitse_nimea(self):
        jaama = self.repo / "claude-jono/skriptit/uusi/asenna.sh.txt"
        jaama.parent.mkdir(parents=True)
        jaama.write_text("echo keskenerainen", encoding="utf-8")   # aiemman keskeytyneen ajon jaama, ei commitissa
        self.kirjoita("claude-jono/skriptit/uusi/asenna.sh.txt", "echo valmis")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, ["claude-jono/skriptit/uusi/asenna.sh.txt"])
        self.assertEqual(ohitetut, [])
        self.assertEqual(jaama.read_text(encoding="utf-8"), "echo valmis")

    def test_tunnettu_seuraamaton_jaama_samalla_sisallolla_kopioidaan(self):
        jaama = self.repo / "claude-jono/skriptit/uusi/asenna.sh.txt"
        jaama.parent.mkdir(parents=True)
        jaama.write_text("echo valmis", encoding="utf-8")
        self.kirjoita("claude-jono/skriptit/uusi/asenna.sh.txt", "echo valmis")
        kopioidut, _ = self.poimi()
        self.assertEqual(kopioidut, ["claude-jono/skriptit/uusi/asenna.sh.txt"])   # palautetaan, jotta ajuri commitoi sen

    def test_tunnettu_sama_sisalto_kuin_commitissa_ei_ole_muutos(self):
        self.kirjoita("claude-jono/skriptit/paketti/asenna.sh.txt", "echo tarkastettu")
        self.assertEqual(self.poimi(), ([], []))

    def _riko_blob(self):
        sha = self.git("rev-parse", "HEAD:claude-jono/skriptit/paketti/asenna.sh.txt").stdout.decode().strip()
        (self.repo / ".git/objects" / sha[:2] / sha[2:]).unlink()

    def test_virhe_vioittunut_objekti_ei_tee_tiedostosta_uutta(self):
        # Tarkastus 25.12.2026 (#649 loydos 2): cat-file epaonnistuu, rev-parse HEAD onnistuu. Polku on yha HEADin puussa,
        # joten sita ei saa korvata, vaikka tyopuun tiedostokin puuttuisi.
        self._riko_blob()
        self.skripti.unlink()
        self.assertEqual(ajuri.vain_lisays(self.repo, "claude-jono/skriptit/paketti/asenna.sh.txt", b"echo vaihdettu"), "esta")
        self.kirjoita("claude-jono/skriptit/paketti/asenna.sh.txt", "echo vaihdettu")
        kopioidut, ohitetut = self.poimi()
        self.assertEqual(kopioidut, [])
        self.assertEqual([p for p, _ in ohitetut], ["claude-jono/skriptit/paketti/asenna.sh.txt"])
        self.assertFalse(self.skripti.exists())

    def test_tunnettu_vioittunut_objekti_ei_esta_aidosti_uutta_tiedostoa(self):
        self._riko_blob()
        self.assertEqual(ajuri.vain_lisays(self.repo, "claude-jono/skriptit/paketti/uusi.sh.txt", b"echo uusi"), "kirjoita")

    def test_virhe_puun_luku_epaonnistuu_ratkaisee_tyopuu(self):
        # HEAD osoittaa olemattomaan committiin: git ei vastaa luotettavasti, joten olemassa oleva nimi estaa.
        (self.repo / ".git/HEAD").write_text("0" * 40 + "\n", encoding="utf-8")
        self.assertEqual(ajuri.vain_lisays(self.repo, "claude-jono/skriptit/paketti/asenna.sh.txt", b"echo vaihdettu"), "esta")

    def test_virhe_normalisoimaton_polku_ei_ohita_suojaa(self):
        # Tarkastus 25.12.2026 (#649 loydos 3): poiminta normalisoi tar-jasenen nimen (posixpath.normpath) ennen
        # etuliitevertailua, ja vapaa_docs_polku hylkaa tyhjat, "."- ja ".."-osat.
        import posixpath
        for raaka in ("claude-jono/./skriptit/paketti/asenna.sh.txt", "claude-jono//skriptit/paketti/asenna.sh.txt",
                      "claude-jono/x/../skriptit/paketti/asenna.sh.txt", "./claude-jono/skriptit/paketti/asenna.sh.txt"):
            self.assertTrue(posixpath.normpath(raaka).startswith(ajuri.VAIN_LISAYS), raaka)
            self.assertFalse(ajuri.vapaa_docs_polku(raaka), raaka)       # normalisoimaton muoto ei kelpaa sellaisenaan


if __name__ == "__main__":
    unittest.main()
