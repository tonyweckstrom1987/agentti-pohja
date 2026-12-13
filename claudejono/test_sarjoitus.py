"""PR-sarjoitus (A1174): saannot yksikkotesteina ja kytkenta ajuri.aja():n kautta (oikea git-repo, ei verkkoa)."""
import io
import json
import subprocess
import unittest
import urllib.error
from contextlib import redirect_stderr

from claudejono import ajuri, sarjoitus
from claudejono.test_ajuri import KELVOLLINEN, Pohja

TAVOITE = "Tavoite: yllapito\n"


def avoimet(*prt):
    """prt: (nro, [tiedostot]) -> hae_avoimet-korvike."""
    lista = [{"nro": n, "tiedostot": list(t)} for n, t in prt]
    return lambda repo: lista


class Polut(unittest.TestCase):
    def test_polut_ja_nimet(self):
        p = sarjoitus.tehtavan_polut("Muuta `claudejono/ajuri.py` ja agentti/pr_kutsu.py. Myos `kehote.md`.")
        self.assertEqual(p, {"claudejono/ajuri.py", "agentti/pr_kutsu.py", "kehote.md"})

    def test_url_absoluuttinen_ja_docs_ulos_ohitetaan(self):
        p = sarjoitus.tehtavan_polut("Katso https://github.com/x/y/blob/main/a/b.py, /opt/agentscope/tyo/x.md ja "
                                     "docs-ulos/claude-jono/koulu/a.md seka docs/muutokset/yo-x.md")
        self.assertEqual(p, set())

    def test_pisteella_loppuva_lause(self):
        self.assertEqual(sarjoitus.tehtavan_polut("Korjaa aivo/agentit/vartija.py."), {"aivo/agentit/vartija.py"})

    def test_kieltolause_ei_ole_muutos(self):
        # Vika 8.12.2026: tehtava 2026-12-08-09 odotti 5 h, koska Rajat-kohta kielsi muuttamasta ajuria.
        teksti = ("Lisaa alikomento tiedostoon `agentti/github_luku.py`.\n## Rajat\n"
                  "Vain GET. Ei muutoksia tiedostoon `claudejono/ajuri.py` (avoin muutos toisessa PR:ssa). "
                  "\u00c4l\u00e4 muuta tiedostoa claudejono/kehote.md; ala koske `tools/x.sh`. Ei saa muuttaa a/b.py.")
        self.assertEqual(sarjoitus.tehtavan_polut(teksti), {"agentti/github_luku.py"})

    def test_ei_muuta_kuin_on_muutos(self):
        p = sarjoitus.tehtavan_polut("Ei muuta kuin `claudejono/ajuri.py`. Muuta myos agentti/a.py.")
        self.assertEqual(p, {"claudejono/ajuri.py", "agentti/a.py"})

    def test_kieltolause_vain_omassa_lauseessaan(self):
        p = sarjoitus.tehtavan_polut("Muuta claudejono/laatu.py. Ei muutoksia: claudejono/ajuri.py.\nTesti test/t.py.")
        self.assertEqual(p, {"claudejono/laatu.py", "test/t.py"})

    def test_rajaus_kuin_tai_paitsi_on_muutos(self):
        # Tarkastajan loydos #580: "muuta vain X" -muodot eivat ole kieltoja.
        for lause in ("Ala muuta muita tiedostoja kuin `claudejono/ajuri.py`.",
                      "Ei muutoksia muualle kuin claudejono/ajuri.py.",
                      "\u00c4l\u00e4 koske muuhun kuin claudejono/ajuri.py.",
                      "Rajat: ei saa muuttaa mitaan paitsi claudejono/ajuri.py."):
            with self.subTest(lause=lause):
                self.assertEqual(sarjoitus.tehtavan_polut(lause), {"claudejono/ajuri.py"})

    def test_kuvaileva_ei_muuta_ei_ole_kielto(self):
        p = sarjoitus.tehtavan_polut("Varmista etta korjaus ei muuta API:a ja paivita a/b.py. Tama PR ei muuta c/d.py:ta.")
        self.assertEqual(p, {"a/b.py", "c/d.py"})

    def test_kielto_listan_ja_otsikon_jalkeen(self):
        p = sarjoitus.tehtavan_polut("- \u00c4l\u00e4 muuta `a/b.py`:ta\n**Rajat:** ei muutoksia c/d.py:hyn\n"
                                     "Muuta e/f.py ja ala muuta g/h.py:ta")
        self.assertEqual(p, {"e/f.py"})

    def test_muutos_kiellon_jalkeen_sailyy(self):
        # Tarkastajan loydos #580 (d9bb8ab): kielto ei saa pudottaa saman lauseen myohempia muutoksia.
        tapaukset = {
            "\u00c4l\u00e4 muuta claudejono/ajuri.py:t\u00e4 ja korjaa claudejono/laatu.py.": {"claudejono/laatu.py"},
            "Ei muutoksia a/b.py:hyn, muuta c/d.py.": {"c/d.py"},
            "Ala koske a/b.py:hyn vaan muuta c/d.py.": {"c/d.py"},
            "Ala muuta `a/b.py`, `c/d.py` tai e/f.py ja korjaa g/h.py.": {"g/h.py"},
            "Ala muuta tiedostoja a/b.py ja c/d.py; muuta e/f.py ja ala muuta g/h.py": {"e/f.py"},
        }
        for lause, odotettu in tapaukset.items():
            with self.subTest(lause=lause):
                self.assertEqual(sarjoitus.tehtavan_polut(lause), odotettu)

    def test_muutos_ennen_kieltoa_sailyy(self):
        p = sarjoitus.tehtavan_polut("Muuta `claudejono/laatu.py` (ala muuta claudejono/ajuri.py:ta). Rajat: ala koske a/b.py.")
        self.assertEqual(p, {"claudejono/laatu.py"})

    def test_kieltolause_ei_esta_tarkistuksessa(self):
        teksti = TAVOITE + "PR: muuta agentti/github_luku.py. Ei muutoksia tiedostoon claudejono/ajuri.py."
        syy, _ = sarjoitus.tarkista(teksti, avoimet((578, ["claudejono/ajuri.py"])), repot=("agentti-pohja",))
        self.assertIsNone(syy)

    def test_repot(self):
        self.assertEqual(sarjoitus.tehtavan_repot("mcp-model-router: korjaa src/a.ts"), ["mcp-model-router"])
        self.assertEqual(sarjoitus.tehtavan_repot("korjaa claudejono/ajuri.py"), ["agentti-pohja"])
        self.assertEqual(sarjoitus.tehtavan_repot("kirjoita aanikirja"), [])
        self.assertEqual(sarjoitus.tehtavan_repot("mcp-model-router-npm"), [])   # nimen osa ei ole repo

    def test_docs_polku_ei_ole_agentti_pohjaa(self):
        self.assertEqual(sarjoitus.tehtavan_repot("kirjoita koulu/git-tiimityo-harjoitukset.md ja aanikirjat/matka/M1.md"), [])
        self.assertEqual(sarjoitus.tehtavan_repot("uusi tiedosto claudejono/uusi_moduuli.py"), ["agentti-pohja"])

    def test_docs_tehtava_ei_jaa_pr_rajaan(self):
        viisi = avoimet(*[(n, ["x/%d.py" % n]) for n in range(1, 6)])
        teksti = "Kirjoita koulu/git-tiimityo-harjoitukset.md: miten PR avataan ja katselmoidaan."
        self.assertEqual(sarjoitus.tarkista(teksti, viisi), (None, ""))

    def test_pr_tehtava_vain_isoilla(self):
        self.assertTrue(sarjoitus.on_pr_tehtava("Yksi PR."))
        self.assertTrue(sarjoitus.on_pr_tehtava("avaa PR:n"))
        self.assertFalse(sarjoitus.on_pr_tehtava("pr_kutsu.py ja pr-tila"))

    def test_viitteet(self):
        self.assertEqual(sarjoitus.viitatut_prt("jatka PR #505, PR:n 506 ja https://github.com/a/b/pull/511"), {505, 506, 511})

    def test_sama_tiedosto_kokonaisina_osina(self):
        self.assertTrue(sarjoitus.sama_tiedosto("ajuri.py", "claudejono/ajuri.py"))
        self.assertTrue(sarjoitus.sama_tiedosto("claudejono/ajuri.py", "claudejono/ajuri.py"))
        self.assertFalse(sarjoitus.sama_tiedosto("ajuri.py", "claudejono/test_ajuri.py"))
        self.assertFalse(sarjoitus.sama_tiedosto("claudejono/ajuri.py", "yojono/ajuri.py"))


class Saannot(unittest.TestCase):
    T = "Korjaa `claudejono/ajuri.py`. Yksi PR."

    def test_sama_tiedosto_avoimessa_pr_odottaa(self):
        syy, _ = sarjoitus.tarkista(self.T, avoimet((505, ["claudejono/ajuri.py"])))
        self.assertIn("agentti-pohja#505", syy)
        self.assertIn("claudejono/ajuri.py", syy)

    def test_jatkaa_samaa_pr_sallitaan(self):
        syy, _ = sarjoitus.tarkista(self.T + " Jatka PR #505.", avoimet((505, ["claudejono/ajuri.py"])))
        self.assertIsNone(syy)

    def test_viittaus_toiseen_pr_ei_ohita_tormaysta(self):
        syy, _ = sarjoitus.tarkista(self.T + " Vrt. PR #401.", avoimet((300, ["claudejono/ajuri.py"]), (401, ["a/b.py"])))
        self.assertIn("agentti-pohja#300", syy)

    def test_piste_kauttaviiva_ja_repoetuliite_osuvat(self):
        pr = avoimet((300, ["claudejono/ajuri.py"]))
        self.assertIn("#300", sarjoitus.tarkista("Korjaa ./claudejono/ajuri.py. PR.", pr)[0])
        self.assertIn("#300", sarjoitus.tarkista("Korjaa agentti-pohja/claudejono/ajuri.py. PR.", pr)[0])

    def test_viittaus_suljettuun_ei_auta(self):
        syy, _ = sarjoitus.tarkista(self.T + " Jatka PR #400.", avoimet((505, ["claudejono/ajuri.py"])))
        self.assertIn("#505", syy)

    def test_eri_tiedosto_sallitaan(self):
        syy, _ = sarjoitus.tarkista(self.T, avoimet((505, ["claudejono/silmukka.py"])))
        self.assertIsNone(syy)

    def test_raja_kymmenen(self):
        yhdeksan = avoimet(*[(n, ["x/%d.py" % n]) for n in range(1, 10)])
        kymmenen = avoimet(*[(n, ["x/%d.py" % n]) for n in range(1, 11)])
        self.assertIsNone(sarjoitus.tarkista(self.T, yhdeksan)[0])
        syy, _ = sarjoitus.tarkista(self.T, kymmenen)
        self.assertIn("10 avointa PR:aa (raja 10)", syy)
        self.assertEqual(sarjoitus.RAJA_AVOIMIA, 10)

    def test_raja_ei_koske_jatkoa(self):
        viisi = avoimet(*[(n, ["x/%d.py" % n]) for n in range(1, 6)])
        self.assertIsNone(sarjoitus.tarkista(self.T + " Jatka PR #3", viisi)[0])

    def test_ei_pr_tehtavaa_ei_tarkisteta(self):
        def ei_saa(repo):
            raise AssertionError("ei lukua")
        self.assertEqual(sarjoitus.tarkista("Kirjoita aanikirja docs-ulos/claude-jono/a.md", ei_saa), (None, ""))
        self.assertEqual(sarjoitus.tarkista("Kirjoita aanikirja. Ei PR:aa repoon.", ei_saa), (None, ""))

    def test_nimenomainen_ei_pr_kielto_ei_ole_pr_tehtava(self):
        for t in ("Ei PR:\u00e4\u00e4, ei commitia agentti-pohjaan.", "Ei haaraa eik\u00e4 PR:\u00e4\u00e4.",
                  "\u00c4l\u00e4 avaa PR:\u00e4\u00e4.", "Rajat: ei uutta PR:\u00e4\u00e4", "Ei PR:\u00e4\u00e4 eik\u00e4 commitia",
                  "Ei PR:aa; ei sudoa."):
            self.assertFalse(sarjoitus.on_pr_tehtava("Avoimia PR:i\u00e4 on 10. " + t), t)

    def test_ehdollinen_tai_rajattu_kielto_on_yha_pr_tehtava(self):
        for t in ("Ei PR:\u00e4\u00e4 ennen testej\u00e4. Avaa sitten PR.", "Avaa PR agentti-pohjaan. Ei PR:\u00e4\u00e4 mcp-doctoriin.",
                  "ei pr-tilaa. Yksi PR."):
            self.assertTrue(sarjoitus.on_pr_tehtava(t), t)

    def test_dokumenttitehtava_ei_jaa_pr_rajaan_kiellolla(self):
        """Vika 13.12.2026: 12-13-20 ja 12-13-29 kielsiv\u00e4t PR:n mutta odottivat agentti-pohjan 10/10-rajan takana."""
        def ei_saa(repo):
            raise AssertionError("ei lukua")
        teksti = ("Agentti-pohjassa on 10/10 avointa PR:\u00e4\u00e4. Kirjoita docs-ulos/claude-jono/suunnitelmat/x.md "
                  "ja tarkista claudejono/ajuri.py:n tila.\n## Rajat\nEi PR:\u00e4\u00e4, ei commitia agentti-pohjaan.")
        self.assertEqual(sarjoitus.tarkista(teksti, ei_saa), (None, ""))
        kymmenen = avoimet(*[(n, ["x/%d.py" % n]) for n in range(1, 11)])
        ilman = teksti.replace("Ei PR:\u00e4\u00e4, ", "")
        self.assertIn("raja 10", sarjoitus.tarkista(ilman, kymmenen)[0])

    def test_lukuvirhe_ei_esta_ja_kirjaa_vain_tyypin(self):
        def virhe(repo):
            raise urllib.error.URLError("salainen-osoite.example")
        syy, huom = sarjoitus.tarkista(self.T, virhe)
        self.assertIsNone(syy)
        self.assertEqual(huom, "agentti-pohja: URLError")

    def test_toinen_repo_tarkistetaan_omana(self):
        nahdyt = []

        def hae(repo):
            nahdyt.append(repo)
            return [{"nro": 9, "tiedostot": ["src/a.ts"]}] if repo == "mcp-model-router" else []
        syy, _ = sarjoitus.tarkista("mcp-model-router: korjaa `src/a.ts`. PR.", hae)
        self.assertEqual(nahdyt, ["mcp-model-router"])
        self.assertIn("mcp-model-router#9", syy)


    def test_kohderepo_rivi_rajaa_kohteen(self):
        # Vika 4.12.2026 (tehtava 2026-12-04-01): routerin maininta taustana + routerin 5/5 PR:aa -> ODOTTAA 3,5 h.
        teksti = ("Kohderepo: agentti-pohja\nTodennus: aja routerin lokia vastaan (mcp-model-router: vitest).\n"
                  "Korjaa yojono/kehitys.sh ja avaa PR.")
        nahdyt = []

        def hae(repo):
            nahdyt.append(repo)
            return [{"nro": n, "tiedostot": ["src/%d.ts" % n]} for n in range(1, sarjoitus.RAJA_AVOIMIA + 1)] if repo == "mcp-model-router" else []
        self.assertEqual(sarjoitus.tehtavan_repot(teksti), ["agentti-pohja"])
        self.assertEqual(sarjoitus.tarkista(teksti, hae), (None, ""))
        self.assertEqual(nahdyt, ["agentti-pohja"])
        ilman = teksti.replace("Kohderepo: agentti-pohja\n", "")
        self.assertIn("mcp-model-router: %d avointa" % sarjoitus.RAJA_AVOIMIA, sarjoitus.tarkista(ilman, hae)[0])   # ilman rivia kuten ennen

    def test_kohderepo_rivin_muodot(self):
        self.assertEqual(sarjoitus.kohderepot("**Kohderepo:** `mcp-model-router`, agentti-pohja."),
                         ["mcp-model-router", "agentti-pohja"])
        self.assertIsNone(sarjoitus.kohderepot("Kohderepo: tuntematon-repo"))   # tuntematon -> vanha paattely
        self.assertIsNone(sarjoitus.kohderepot("katso kohderepo: agentti-pohja"))   # vain rivin alussa
        self.assertEqual(sarjoitus.tehtavan_repot("Kohderepo: tuntematon\nmcp-model-router: korjaa"), ["mcp-model-router"])


class Haku(unittest.TestCase):
    def test_hae_avoimet_lukee_tiedostot_ja_vanhat_nimet(self):
        vastaukset = {
            "https://api.github.com/repos/o/r/pulls?state=open&per_page=100": [{"number": 7}, {"number": "x"}],
            "https://api.github.com/repos/o/r/pulls/7/files?per_page=100": [{"filename": "a/uusi.py", "previous_filename": "a/vanha.py"}],
        }
        tulos = sarjoitus.hae_avoimet("r", omistaja="o", hae=vastaukset.__getitem__)
        self.assertEqual(tulos, [{"nro": 7, "tiedostot": ["a/uusi.py", "a/vanha.py"]}])

    def test_ei_lista_nostaa(self):
        with self.assertRaises(ValueError):
            sarjoitus.hae_avoimet("r", omistaja="o", hae=lambda url: {"message": "Not Found"})


class AjuriKytkenta(Pohja):
    """Kytkenta ajuri.aja():n kautta: sama polku kuin main() -> aja() tuotannossa."""

    def suorita(self):
        kutsut = []

        def f(kom, **kw):
            kutsut.append(kom)
            return subprocess.CompletedProcess(kom, 0, json.dumps({"subtype": "success", "result": "r\nTodennettu kaytossa: t"}), "")
        return f, kutsut

    def aseta(self, korvike):
        ajuri.SARJOITUS_AVOIMET = korvike   # Pohja palauttaa alkuperaisen addCleanupilla

    def test_tehtava_odottaa_eika_saa_tulosta(self):
        self.lisaa_tehtava("2026-12-01-01-a.md", TAVOITE + "Korjaa `claudejono/ajuri.py`. Yksi PR.\n" + KELVOLLINEN, raaka=True)
        self.aseta(avoimet((505, ["claudejono/ajuri.py"])))
        f, kutsut = self.suorita()
        err = io.StringIO()
        with redirect_stderr(err):
            viesti = ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0"}, suorita=f)
        self.assertEqual(viesti, "jono tyhja")
        self.assertIn("2026-12-01-01-a.md ODOTTAA", err.getvalue())
        self.assertIn("agentti-pohja#505", err.getvalue())
        self.assertEqual(kutsut, [])                                   # malli ei kaynnistynyt
        self.assertFalse((self.repo / ajuri.JONO / "tulokset" / "2026-12-01-01-a.md").exists())
        self.assertIsNotNone(ajuri.seuraava_tehtava(self.repo))       # jaa jonoon seuraavaa kierrosta varten

    def test_seuraava_tehtava_ajetaan_odottavan_ohi(self):
        self.lisaa_tehtava("2026-12-01-01-a.md", TAVOITE + "Korjaa `claudejono/ajuri.py`. Yksi PR.\n" + KELVOLLINEN, raaka=True)
        self.lisaa_tehtava("2026-12-01-02-b.md", TAVOITE + "Korjaa `claudejono/silmukka.py`. Yksi PR.\n" + KELVOLLINEN, raaka=True)
        self.aseta(avoimet((505, ["claudejono/ajuri.py"])))
        f, kutsut = self.suorita()
        err = io.StringIO()
        with redirect_stderr(err):
            viesti = ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0"}, suorita=f)
        self.assertIn("2026-12-01-01-a.md ODOTTAA", err.getvalue())
        self.assertIn("2026-12-01-02-b.md VALMIS", viesti)
        self.assertEqual(len(kutsut), 1)

    def test_luku_kerran_per_repo_ja_virhe_ei_esta(self):
        self.lisaa_tehtava("2026-12-01-01-a.md", TAVOITE + "Korjaa `claudejono/ajuri.py`. Yksi PR.\n" + KELVOLLINEN, raaka=True)
        lukuja = []

        def rikki(repo):
            lukuja.append(repo)
            raise urllib.error.HTTPError("u", 502, "x", {}, None)
        self.aseta(rikki)
        f, kutsut = self.suorita()
        err = io.StringIO()
        with redirect_stderr(err):
            viesti = ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0"}, suorita=f)
        self.assertIn("VALMIS", viesti)
        self.assertEqual(lukuja, ["agentti-pohja"])
        self.assertIn("sarjoitus ohitti luvun (agentti-pohja: HTTPError)", err.getvalue())

    def test_poiskytkin(self):
        self.lisaa_tehtava("2026-12-01-01-a.md", TAVOITE + "Korjaa `claudejono/ajuri.py`. Yksi PR.\n" + KELVOLLINEN, raaka=True)
        self.aseta(avoimet((505, ["claudejono/ajuri.py"])))
        f, kutsut = self.suorita()
        viesti = ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0", "CLAUDEJONO_SARJOITUS": "0"}, suorita=f)
        self.assertIn("VALMIS", viesti)


if __name__ == "__main__":
    unittest.main()


class Jatkoviite(unittest.TestCase):
    """Itseparannus 6.12.2026: taustamaininta ei ole jatko, joten se ei ohita rajaa eika samaa tiedostoa."""
    T = "Korjaa `claudejono/ajuri.py`. Yksi PR."
    VIISI = staticmethod(avoimet(*[(n, ["x/%d.py" % n]) for n in range(531, 531 + sarjoitus.RAJA_AVOIMIA)]))   # raja tasan tayteen

    def test_taustamaininta_ei_ohita_rajaa(self):
        t = self.T + " Taustaa: R6-ketjun palat odottavat PR:ien #531, #533 ja #535 yhdistamista."
        syy, _ = sarjoitus.tarkista(t, self.VIISI)
        self.assertIn("avointa PR:aa", syy)

    def test_luettelo_sulkeissa_ei_ole_jatko(self):
        t = self.T + " Agentti-pohjassa oli 5 avointa PR:aa (#531, #532, #533, #534, #535)."
        self.assertIn("avointa PR:aa", sarjoitus.tarkista(t, self.VIISI)[0])

    def test_otsikon_viite_on_jatko(self):
        t = "# Korjaa PR #533 tarkastajan hylkayksen jalkeen\n\n" + self.T
        self.assertIsNone(sarjoitus.tarkista(t, self.VIISI)[0])

    def test_jatkoverbi_kahden_sanan_paassa(self):
        self.assertEqual(sarjoitus.jatkoviitteet("Paivita avoin Aivo-PR #534 uuteen karkeen."), {534})
        self.assertEqual(sarjoitus.jatkoviitteet("Jatka PR:aa #505 ja korjaa https://github.com/a/b/pull/511"), {505, 511})

    def test_taustamaininta_ei_ohita_samaa_tiedostoa(self):
        t = self.T + " Vrt. PR #505, joka odottaa yhdistamista."
        syy, _ = sarjoitus.tarkista(t, avoimet((505, ["claudejono/ajuri.py"])))
        self.assertIn("agentti-pohja#505", syy)


class OdotusIlmoitus(Pohja):
    """Vika 11.12.2026: tehtava 12-11-07 odotti #585:ta noin 5 h, ja syy nakyi vain journalissa."""

    SARJ = [("2026-12-11-07-a.md", "agentti-pohja#585 muuttaa jo tiedostoa docs/x.md: jatka sita PR:aa")]

    def test_ilmoittaa_kerran_vasta_rajan_jalkeen(self):
        viestit = []
        self.assertEqual(ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, viestit.append, nyt=1000), [])
        self.assertEqual(ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, viestit.append, nyt=1000 + 7199), [])
        self.assertEqual(viestit, [])
        self.assertEqual(ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, viestit.append, nyt=1000 + 7200),
                         ["2026-12-11-07-a.md"])
        self.assertEqual(len(viestit), 1)
        self.assertIn("agentti-pohja#585", viestit[0])
        self.assertIn("(2 h)", viestit[0])
        self.assertEqual(ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, viestit.append, nyt=1000 + 99999), [])
        self.assertEqual(len(viestit), 1)

    def test_poistunut_karsitaan_ja_avoin_sailyy(self):
        ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, None, nyt=1000)
        # Kierros, jolla tehtavaa ei tutkittu (toinen ajettiin ensin), mutta se on yha jonossa: ajastin ei nollaannu.
        ajuri.ilmoita_sarjoitetuista(self.tmp, [], None, nyt=2000, avoimet=["2026-12-11-07-a.md"])
        viestit = []
        self.assertEqual(ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, viestit.append, nyt=1000 + 7200),
                         ["2026-12-11-07-a.md"])
        # Tehtava poistui jonosta (tulos kirjoitettu): tila karsitaan, ja uusi odotus alkaa alusta.
        ajuri.ilmoita_sarjoitetuista(self.tmp, [], None, nyt=9000, avoimet=[])
        self.assertEqual(json.loads((self.tmp / ajuri.SARJOITUSILMOITUKSET).read_text()), {})

    def test_lahetysvirhe_ja_rikkinainen_tila_eivat_kaada(self):
        (self.tmp / ajuri.SARJOITUSILMOITUKSET).write_text("[rikki")
        ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, None, nyt=0)

        def rikki(_):
            raise OSError("verkko alhaalla")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, rikki, nyt=7200), [])
        self.assertEqual(ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, lambda _: False, nyt=7200), [])
        viestit = []   # epaonnistunut lahetys yritetaan uudelleen
        self.assertEqual(len(ajuri.ilmoita_sarjoitetuista(self.tmp, self.SARJ, viestit.append, nyt=7300)), 1)

    def test_aja_ilmoittaa_pitkaan_odottaneesta(self):
        self.lisaa_tehtava("2026-12-01-01-a.md", TAVOITE + "Korjaa `claudejono/ajuri.py`. Yksi PR.\n" + KELVOLLINEN, raaka=True)
        ajuri.SARJOITUS_AVOIMET = avoimet((505, ["claudejono/ajuri.py"]))
        (self.tmp / ajuri.SARJOITUSILMOITUKSET).write_text(json.dumps({"2026-12-01-01-a.md": {"eka": 0, "ilmoitettu": False}}))
        viestit = []
        with redirect_stderr(io.StringIO()):
            ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0"},
                      suorita=lambda *a, **k: self.fail("malli ei saa kaynnistya"), laheta=viestit.append)
        odotus = [v for v in viestit if "PR-sarjoitusta" in v]
        self.assertEqual(len(odotus), 1)
        self.assertIn("2026-12-01-01-a.md", odotus[0])
        self.assertIn("agentti-pohja#505", odotus[0])
