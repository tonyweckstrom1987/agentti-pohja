import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claudejono import ajuri, muistirajat
from claudejono.test_ajuri import Pohja


class Laskenta(unittest.TestCase):
    def test_kahdeksan_gigaa_kaksi_kaistaa(self):
        r = muistirajat.laske(8192, 2)
        self.assertEqual(r["vara_mt"], 2048)            # 25 % jaa kontin muulle kaytolle
        self.assertEqual(r["yhteinen_max_mt"], 6144)
        self.assertEqual(r["kaista_max_mt"], 3072)      # yksi kaista enintaan puolet yhteisesta
        self.assertEqual(r["kaista_high_mt"], 2457)
        self.assertLess(r["kaista_high_mt"], r["kaista_max_mt"])

    def test_yksi_kaista_saa_koko_yhteisen_katon(self):
        r = muistirajat.laske(4096, 1)
        self.assertEqual(r["kaista_max_mt"], r["yhteinen_max_mt"])

    def test_vara_on_vahintaan_gigatavu(self):
        self.assertEqual(muistirajat.laske(3072, 2)["vara_mt"], 1024)

    def test_kaistan_katto_ei_koskaan_ylita_yhteista_eika_kontin_muistia(self):
        for muisti in (2048, 3000, 4096, 6144, 8192, 16384, 32768):
            for kaistoja in (1, 2, 3, 4):
                r = muistirajat.laske(muisti, kaistoja)
                self.assertLessEqual(r["kaista_max_mt"], r["yhteinen_max_mt"], (muisti, kaistoja))
                self.assertLess(r["yhteinen_max_mt"], muisti, (muisti, kaistoja))
                self.assertGreaterEqual(muisti - r["yhteinen_max_mt"], 1024, (muisti, kaistoja))

    def test_liian_pieni_kontti_ei_saa_ehdotusta(self):
        with self.assertRaises(muistirajat.MuistiVirhe):
            muistirajat.laske(1536, 2)

    def test_kelvoton_syote_hylataan(self):
        for muisti, kaistoja in ((8192, 0), (8192, 5), (8192, "2"), (0, 2), (-1, 2), (8192.5, 2)):
            with self.assertRaises(muistirajat.MuistiVirhe, msg=(muisti, kaistoja)):
                muistirajat.laske(muisti, kaistoja)

    def test_ehdotus_sisaltaa_rajat_ja_jatkavan_oom_kaytannon(self):
        viipale, dropin = muistirajat.ehdotus(muistirajat.laske(8192, 2))
        self.assertIn("MemoryMax=6144M", viipale)
        self.assertIn("MemorySwapMax=0", viipale)
        for rivi in ("Slice=claudejono.slice", "MemoryHigh=2457M", "MemoryMax=3072M", "MemorySwapMax=0", "TasksMax=2048", "OOMPolicy=continue"):
            self.assertIn(rivi, dropin)

    def test_komentorivi_ei_ehdota_liian_pienelle_kontille(self):
        virhe = io.StringIO()
        with contextlib.redirect_stderr(virhe), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(muistirajat.main(["ehdota", "--muisti-mt", "1000"]), 1)
        self.assertIn("EI EHDOTUSTA", virhe.getvalue())

    def test_komentorivi_tulostaa_molemmat_tiedostot(self):
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            self.assertEqual(muistirajat.main(["ehdota", "--muisti-mt", "8192", "--kaistoja", "2"]), 0)
        self.assertIn("claudejono.slice", ulos.getvalue())
        self.assertIn("muistirajat.conf", ulos.getvalue())


class Laskuri(unittest.TestCase):
    def setUp(self):
        # Ei enterContextia: se tuli vasta Python 3.11:een, ja repo tukee versiota 3.10.
        hak = tempfile.TemporaryDirectory()
        self.addCleanup(hak.cleanup)
        self.tmp = Path(hak.name)
        self.proc = self.tmp / "cgroup"
        self.juuri = self.tmp / "sys"

    def kirjoita(self, polku="/system.slice/claude-jono@2.service", tapahtumat="low 0\nhigh 3\nmax 7\noom 2\noom_kill 2\noom_group_kill 0\n"):
        self.proc.write_text(f"0::{polku}\n")
        hak = self.juuri / polku.lstrip("/")
        hak.mkdir(parents=True, exist_ok=True)
        (hak / "memory.events").write_text(tapahtumat)

    def test_lukee_oom_kill_rivin_eika_oom_rivia(self):
        self.kirjoita()
        self.assertEqual(muistirajat.oom_laskuri(self.proc, self.juuri), 2)

    def test_puuttuva_tiedosto_tai_v1_palauttaa_none(self):
        self.assertIsNone(muistirajat.oom_laskuri(self.tmp / "eiole", self.juuri))
        self.proc.write_text("12:memory:/lxc/115\n")
        self.assertIsNone(muistirajat.oom_laskuri(self.proc, self.juuri))
        self.proc.write_text("0::/eiole.service\n")
        self.assertIsNone(muistirajat.oom_laskuri(self.proc, self.juuri))

    def test_polku_ei_saa_nousta_ylos(self):
        self.kirjoita()
        self.proc.write_text("0::/../../etc\n")
        self.assertIsNone(muistirajat.oom_laskuri(self.proc, self.juuri))

    def test_sotkuinen_sisalto_ei_kaada(self):
        self.kirjoita(tapahtumat="oom_kill moi\nroskaa\n")
        self.assertIsNone(muistirajat.oom_laskuri(self.proc, self.juuri))

    def test_meminfo(self):
        p = self.tmp / "meminfo"
        p.write_text("MemTotal:        8388608 kB\nMemFree: 1 kB\n")
        self.assertEqual(muistirajat.kontin_muisti_mt(p), 8192)
        p.write_text("MemFree: 1 kB\n")
        with self.assertRaises(muistirajat.MuistiVirhe):
            muistirajat.kontin_muisti_mt(p)


class Huomio(unittest.TestCase):
    def test_laskurin_kasvu_on_varma_merkki(self):
        h = muistirajat.huomio(2, 5, 0)
        self.assertTrue(h.startswith("MUISTIRAJA:"))
        self.assertIn("3 prosessin", h)
        self.assertIn("2 -> 5", h)

    def test_ei_kasvua_ei_huomiota(self):
        for ennen, jalkeen, koodi in ((2, 2, 0), (None, None, 0), (None, 3, 1), (3, None, 1), (5, 2, 0)):
            self.assertEqual(muistirajat.huomio(ennen, jalkeen, koodi), "", (ennen, jalkeen, koodi))

    def test_pelkka_sigkill_kirjataan_epavarmana(self):
        for koodi in (-9, 137):
            h = muistirajat.huomio(None, None, koodi)
            self.assertIn("SIGKILL", h)
            self.assertNotIn("MUISTIRAJA:", h)


class AjuriKirjaaMuistirajan(Pohja):
    """Ajuri kirjaa muistirajaan kuolleen ajon selvasti ja jatkaa seuraavaan tehtavaan."""

    def laskuri(self, arvot):
        arvot = iter(arvot)
        return mock.patch.object(ajuri.muistirajat, "oom_laskuri", lambda *a, **k: next(arvot))

    def tulos(self, nimi):
        tarkistus = Path(tempfile.mkdtemp(dir=self.tmp))
        subprocess.run(["git", "clone", "-q", str(self.origin), str(tarkistus)], check=True, capture_output=True)
        return (tarkistus / ajuri.JONO / "tulokset" / nimi).read_text()

    def test_tapettu_lapsi_kirjataan_ja_seuraava_tehtava_ajetaan(self):
        self.lisaa_tehtava("2026-10-30-01-a.md")
        self.lisaa_tehtava("2026-10-30-02-b.md")
        vastaukset = iter([subprocess.CompletedProcess([], 137, "", ""),
                           subprocess.CompletedProcess([], 0, json.dumps({"subtype": "success", "result": "valmis\nTodennettu kaytossa: testi"}), "")])
        with self.laskuri([4, 5, 5, 5]):
            eka = ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0"}, suorita=lambda kom, **kw: next(vastaukset))
            toka = ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0"}, suorita=lambda kom, **kw: next(vastaukset))
        self.assertIn("2026-10-30-01-a.md EPAONNISTUI", eka)
        self.assertIn("2026-10-30-02-b.md VALMIS", toka)
        t1 = self.tulos("2026-10-30-01-a.md")
        self.assertIn("MUISTIRAJA: ydin lopetti 1 prosessin", t1)
        self.assertIn("oom_kill 4 -> 5", t1)
        self.assertNotIn("MUISTIRAJA", self.tulos("2026-10-30-02-b.md"))

    def test_aikakatkaisu_jonka_aikana_ydin_tappoi_prosessin_kertoo_syyn(self):
        # 23.12.2026: tuloksessa luki vain "aikakatkaisu", vaikka kontti oli ollut muistin lopussa.
        self.lisaa_tehtava("2026-10-30-01-a.md")

        def f(kom, **kw):
            raise subprocess.TimeoutExpired(kom, 1)
        with self.laskuri([0, 2]):
            self.assertIn("EPAONNISTUI", ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0"}, suorita=f))
        t = self.tulos("2026-10-30-01-a.md")
        self.assertIn("MUISTIRAJA: ydin lopetti 2 prosessin", t)
        self.assertIn("aikakatkaisu", t)

    def test_agentti_jai_eloon_mutta_sen_testi_tapettiin(self):
        self.lisaa_tehtava("2026-10-30-01-a.md")
        ok = subprocess.CompletedProcess([], 0, json.dumps({"subtype": "success", "result": "raportti\nTodennettu kaytossa: testi"}), "")
        with self.laskuri([7, 8]):
            ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0"}, suorita=lambda kom, **kw: ok)
        t = self.tulos("2026-10-30-01-a.md")
        self.assertIn("MUISTIRAJA:", t)
        self.assertIn("raportti", t)

    def test_ilman_luettavaa_laskuria_ajo_toimii_kuten_ennen(self):
        self.lisaa_tehtava("2026-10-30-01-a.md")
        ok = subprocess.CompletedProcess([], 0, json.dumps({"subtype": "success", "result": "raportti\nTodennettu kaytossa: testi"}), "")
        with self.laskuri([None, None]):
            self.assertIn("VALMIS", ajuri.aja(self.repo, self.tmp, env={"CLAUDEJONO_ITSESUUNNITTELU": "0"}, suorita=lambda kom, **kw: ok))
        self.assertNotIn("MUISTIRAJA", self.tulos("2026-10-30-01-a.md"))
        self.assertNotIn("SIGKILL", self.tulos("2026-10-30-01-a.md"))


if __name__ == "__main__":
    unittest.main()
