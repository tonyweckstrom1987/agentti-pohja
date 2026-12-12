"""Ehdotusnumerot: kasvava laskuri (numerolaskuri.txt), numeroita ei kierrateta. Vanha '/hyvaksy 3' ei voi osua uuteen ehdotukseen.
Tilapaishakemistot; ei verkkoa. Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import sys as _sys, pathlib as _pl  # tuontipolku: CI ajaa repon juuresta, tuotanto paivakatsaus/-hakemistosta
_sys.path[:0] = [str(_pl.Path(__file__).resolve().parent.parent), str(_pl.Path(__file__).resolve().parent)]
import multiprocessing
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import proposals  # noqa: E402

CHAT = "424242"
ENV = {"TELEGRAM_TOKEN": "1:T", "TELEGRAM_CHAT_ID": CHAT, "PROFIILI_POLKU": "PLACEHOLDER", "LLM_BASE_URL": "http://x.test/v1", "LLM_API_KEY": "k"}
NYT = datetime(2026, 10, 14, 5, 0, tzinfo=timezone.utc)
PAIVA = timedelta(days=1)


class Pohja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.r = Path(self.tmp.name)
        self.ehd = self.r / "ehdotukset"
        self.ehd.mkdir()
        self.loki = self.r / "loki.log"
        self.paikka = mock.patch.object(config, "SALLITUT_POLUT", [str(self.ehd)])
        self.paikka.start()

    def tearDown(self):
        self.paikka.stop()
        self.tmp.cleanup()

    def luo(self, tekstit, nyt=NYT):
        return proposals.luo_ehdotukset(tekstit, nyt=nyt, hakemisto=self.ehd)

    def numerot(self, luodut):
        return [e["n"] for e in luodut]

    def laskuri(self):
        return int((self.ehd / "numerolaskuri.txt").read_text(encoding="utf-8").strip())

    def komento(self, teksti, nyt=NYT):
        env = dict(ENV, PROFIILI_POLKU=str(self.ehd / "p.md"))
        return proposals.kasittele_komento(CHAT, teksti, env=env, nyt=nyt, hakemisto=self.ehd, loki=self.loki)


class EiKierratysTesti(Pohja):
    def test_hyvaksytyn_numero_ei_vapaudu(self):
        self.assertEqual(self.numerot(self.luo(["A", "B", "C"])), [1, 2, 3])
        proposals.approve(2, nyt=NYT, hakemisto=self.ehd, loki=self.loki)
        self.assertEqual(self.numerot(self.luo(["D"])), [4])                                 # ei 2:ta samana paivana
        self.assertEqual(self.numerot(self.luo(["E"], nyt=NYT + PAIVA)), [5])                 # eika seuraavana (ennen: 2)

    def test_vanhentuneen_numero_ei_vapaudu(self):
        self.luo(["Vanha"], nyt=NYT - 10 * PAIVA)
        self.assertEqual(self.numerot(self.luo(["Uusi"])), [2])                               # vanha (1) vanhentui, uusi saa 2
        self.assertEqual(self.laskuri(), 2)

    def test_numerot_vain_kasvavat_usean_paivan_yli(self):
        kaikki = []
        for paiva in range(6):
            luodut = self.luo([f"Ehdotus {paiva}-{i}" for i in range(3)], nyt=NYT + paiva * PAIVA)
            kaikki += self.numerot(luodut)
            proposals.vanhenna(NYT + paiva * PAIVA, self.ehd)
        self.assertEqual(kaikki, list(range(1, 19)))
        self.assertEqual(len(set(kaikki)), len(kaikki))

    def test_vanha_hyvaksy_komento_ei_osu_uuteen_ehdotukseen(self):
        self.luo(["Ensimmainen", "Toinen", "Kolmas"])                                         # 1-3, "viesti" nayttaa /hyvaksy 3
        self.assertIn("Hyvaksytty", self.komento("/hyvaksy 3"))                                # Tony hyvaksyi kolmannen
        uusi = self.luo(["Uusi ehdotus"], nyt=NYT + 2 * PAIVA)
        self.assertEqual(self.numerot(uusi), [4])
        # Tony vastaa vanhaan viestiin uudelleen: /hyvaksy 3 -> ei avointa ehdotusta; uusi (4) pysyy PENDING
        self.assertEqual(self.komento("/hyvaksy 3", nyt=NYT + 2 * PAIVA), "Ei avointa ehdotusta numerolla 3")
        self.assertEqual([e["n"] for e in proposals.avoimet(self.ehd)], [1, 2, 4])
        self.assertEqual(proposals.avoimet(self.ehd)[-1]["teksti"], "Uusi ehdotus")

    def test_vanhentuneen_vanha_numero_ei_hyvaksy_uutta(self):
        self.luo(["Vanha A", "Vanha B"], nyt=NYT - 9 * PAIVA)                                 # 1, 2
        uudet = self.luo(["Uusi C"])                                                           # vanhat vanhenevat; uusi saa 3
        self.assertEqual(self.numerot(uudet), [3])
        self.assertEqual(self.komento("/hyvaksy 1"), "Ei avointa ehdotusta numerolla 1")
        self.assertEqual(self.komento("/hyvaksy 2"), "Ei avointa ehdotusta numerolla 2")
        self.assertEqual([e["n"] for e in proposals.avoimet(self.ehd)], [3])


class LaskuriTiedostoTesti(Pohja):
    def test_laskuri_kirjoitetaan_ja_kasvaa(self):
        self.assertFalse((self.ehd / "numerolaskuri.txt").exists())
        self.luo(["A", "B"])
        self.assertEqual(self.laskuri(), 2)
        self.luo(["C"])
        self.assertEqual(self.laskuri(), 3)

    def test_laskuri_kirjoitetaan_atomisesti_eika_jata_tmp_tiedostoja(self):
        with mock.patch.object(proposals.os, "replace", wraps=os.replace) as rep:
            self.luo(["A"])
        self.assertTrue(any(str(c[0][1]).endswith("numerolaskuri.txt") and ".tmp" in str(c[0][0]) for c in rep.call_args_list))
        self.assertTrue(all(not n.startswith(".") for n in os.listdir(self.ehd)))

    def test_puuttuva_laskuri_johdetaan_tiedostoista(self):
        self.luo(["A", "B", "C"])
        (self.ehd / "numerolaskuri.txt").unlink()
        self.assertEqual(self.numerot(self.luo(["D"])), [4])                                  # ei 1
        self.assertEqual(self.laskuri(), 4)

    def test_laskuri_ei_voi_olla_tiedostojen_numeroa_pienempi(self):
        self.luo(["A", "B", "C"])
        (self.ehd / "numerolaskuri.txt").write_text("1\n", encoding="utf-8")                  # kasin pienennetty
        self.assertEqual(self.numerot(self.luo(["D"])), [4])

    def test_rikkinainen_laskuri_ei_luo_tiedostoja(self):
        for teksti in ("rikki", "", "-3", "1.5", "99999999999", "1 2", "0x10"):
            with self.subTest(teksti=teksti):
                (self.ehd / "numerolaskuri.txt").write_text(teksti, encoding="utf-8")
                with self.assertRaises(proposals.ProposalVirhe):
                    self.luo(["A"])
                self.assertEqual([p.name for p in self.ehd.iterdir() if p.name.startswith("PENDING")], [])

    def test_laskuri_symlink_hylataan(self):
        ulko = self.r / "ulko.txt"
        ulko.write_text("50\n", encoding="utf-8")
        (self.ehd / "numerolaskuri.txt").symlink_to(ulko)
        with self.assertRaises(proposals.ProposalVirhe):
            self.luo(["A"])
        self.assertEqual(ulko.read_text(encoding="utf-8"), "50\n")

    def test_suunnittele_ei_kirjoita_laskuria_ja_ennustaa_samat_numerot(self):
        self.luo(["A"])
        ennen = self.laskuri()
        suunnitelma = proposals.suunnittele(["B", "C"], nyt=NYT, hakemisto=self.ehd)
        self.assertEqual(self.laskuri(), ennen)
        self.assertEqual([e["n"] for e in suunnitelma], [2, 3])
        self.assertEqual(self.numerot(self.luo(["B", "C"])), [2, 3])

    def test_duplikaatti_ei_kuluta_numeroa(self):
        self.luo(["A"])
        self.assertEqual(self.numerot(self.luo(["a", "B"])), [2])
        self.assertEqual(self.laskuri(), 2)

    def test_rikkinaisen_ehdotustiedoston_numero_ei_palaa(self):
        (self.ehd / "PENDING-2026-10-14-5.md").write_text("roskaa", encoding="utf-8")
        self.assertEqual(self.numerot(self.luo(["A"])), [6])


class RajaTesti(Pohja):
    def test_numerot_1_9999_ja_sen_jalkeen_ei_uusia_eika_kierratysta(self):
        luodut = self.luo([f"Ehdotus numero {i}" for i in range(120)])
        self.assertEqual(self.numerot(luodut), list(range(1, 121)))
        (self.ehd / "numerolaskuri.txt").write_text("9999\n", encoding="utf-8")
        for i in range(120):
            proposals.approve(i + 1, nyt=NYT, hakemisto=self.ehd, loki=self.loki)
        with self.assertRaises(proposals.ProposalVirhe) as ctx:
            self.luo(["Seuraava"])
        self.assertIn("loppu", str(ctx.exception).lower())
        self.assertEqual(len(list(self.ehd.glob("PENDING-*.md"))), 120)

    def test_erassa_loppuessa_luodaan_mahtuvat(self):
        (self.ehd / "numerolaskuri.txt").write_text("9997\n", encoding="utf-8")
        luodut = self.luo(["X", "Y", "Z"])
        self.assertEqual(self.numerot(luodut), [9998, 9999])
        with self.assertRaises(proposals.ProposalVirhe):
            self.luo(["W"])

    def test_suunnittele_loppuessa_nostaa_saman_virheen(self):
        (self.ehd / "numerolaskuri.txt").write_text("9999\n", encoding="utf-8")
        with self.assertRaises(proposals.ProposalVirhe):
            proposals.suunnittele(["Uusi"], nyt=NYT, hakemisto=self.ehd)

    def test_tyhja_syote_ei_nosta_virhetta_vaikka_numerot_loppu(self):
        (self.ehd / "numerolaskuri.txt").write_text("9999\n", encoding="utf-8")
        self.assertEqual(self.luo([]), [])
        self.assertEqual(self.luo(["", None]), [])


def _lapsi(ehd, jono, este, nimi):
    from unittest import mock as _mock
    with _mock.patch.object(config, "SALLITUT_POLUT", [str(ehd)]):
        este.wait(10)
        try:
            luodut = proposals.luo_ehdotukset([nimi], nyt=NYT, hakemisto=ehd)
            jono.put([e["n"] for e in luodut])
        except Exception as e:
            jono.put(type(e).__name__)


class RinnakkaisuusTesti(Pohja):
    def test_rinnakkaiset_prosessit_saavat_eri_numerot(self):
        ctx = multiprocessing.get_context("fork")
        jono, este = ctx.Queue(), ctx.Barrier(5)
        prosessit = [ctx.Process(target=_lapsi, args=(self.ehd, jono, este, f"Rinnakkainen {i}")) for i in range(5)]
        for p in prosessit:
            p.start()
        tulokset = [jono.get(timeout=30) for _ in prosessit]
        for p in prosessit:
            p.join(30)
        kaikki = sorted(n for t in tulokset if isinstance(t, list) for n in t)
        self.assertEqual(kaikki, [1, 2, 3, 4, 5], msg=tulokset)
        self.assertEqual(self.laskuri(), 5)


if __name__ == "__main__":
    unittest.main()
