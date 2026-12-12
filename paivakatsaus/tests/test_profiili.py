"""unittest-testit profiili.py:lle. Tilapaisprofiilit tempfile-hakemistossa (config.SALLITUT_POLUT paikataan vain testeissa);
oikea profiili/tony_profiili.md luetaan vain lukien. Ei verkkoa, ei salaisuuksia.
Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import os
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
import profiili as pr  # noqa: E402

NYT = date(2026, 10, 14)
OIKEA = ROOT / "profiili" / "tony_profiili.md"

PERUS = """---
versio: 1
paivitetty: 2026-10-13
---
## tavoitteet
- Valmistua.
## prioriteetit
1. Koulu
## projektit
- trendiagentti: toimii
## koulu
tyyppi: ohjelmistokehittajakoulutus
## tyyli
- suomeksi, tiiviisti
## rajat
- ei kryptoa
"""


class Pohja(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hakemisto = Path(self.tmp.name) / "profiili"
        self.hakemisto.mkdir()
        self.paikka = mock.patch.object(config, "SALLITUT_POLUT", [str(self.hakemisto)])
        self.paikka.start()

    def tearDown(self):
        self.paikka.stop()
        self.tmp.cleanup()

    def kirjoita(self, teksti, nimi="p.md"):
        polku = self.hakemisto / nimi
        polku.write_bytes(teksti.encode("utf-8") if isinstance(teksti, str) else teksti)
        return polku

    def lataa(self, teksti, **kw):
        return pr.lataa_profiili(self.kirjoita(teksti), nyt=NYT, **kw)


class KelvollinenTesti(Pohja):
    @unittest.skipUnless(OIKEA.is_file(), "ajonaikainen profiili/ on vain tuotantokopiossa (ei repossa)")
    def test_oikea_profiili_ei_anna_varoituksia(self):
        # config.SALLITUT_POLUT on tassa testissa oikea lista, ei paikattu
        self.paikka.stop()
        try:
            teksti, varoitukset = pr.lataa_profiili(OIKEA, nyt=NYT)
        finally:
            self.paikka.start()
        self.assertEqual(varoitukset, [])
        for osio in pr.PAKOLLISET_OSIOT:
            self.assertIn(f"## {osio}", teksti)
        self.assertLessEqual(len(teksti.encode("utf-8")), pr.PROFIILI_MAX_TAVUA)

    def test_kelvollinen_tilapaisprofiili(self):
        teksti, varoitukset = self.lataa(PERUS)
        self.assertEqual(varoitukset, [])
        self.assertEqual(teksti, PERUS)
        self.assertIsInstance(teksti, str)

    def test_crlf_rivinvaihdot(self):
        teksti, varoitukset = self.lataa(PERUS.replace("\n", "\r\n"))
        self.assertEqual(varoitukset, [])
        self.assertIn("## tavoitteet", teksti)

    def test_polku_ymparistosta(self):
        polku = self.kirjoita(PERUS)
        teksti, _ = pr.lataa_profiili(env={"PROFIILI_POLKU": str(polku)}, nyt=NYT)
        self.assertIn("## rajat", teksti)
        with self.assertRaises(pr.ProfiiliVirhe):
            pr.lataa_profiili(env={}, nyt=NYT)
        with self.assertRaises(pr.ProfiiliVirhe):
            pr.lataa_profiili(env={"PROFIILI_POLKU": "   "}, nyt=NYT)


class KokoTesti(Pohja):
    def test_tasan_6000_tavua_hyvaksytaan_ja_6001_hylataan(self):
        taytto = "x" * (pr.PROFIILI_MAX_TAVUA - len(PERUS.encode("utf-8")) - 1) + "\n"
        teksti, _ = self.lataa(PERUS + taytto)
        self.assertEqual(len((PERUS + taytto).encode("utf-8")), 6000)
        with self.assertRaises(pr.ProfiiliVirhe) as ctx:
            self.lataa(PERUS + taytto + "y")
        self.assertIn("liian suuri", str(ctx.exception))

    def test_moniavtuiset_merkit_lasketaan_tavuina(self):
        taytto = "\u00e4" * 3000 + "\n"                                  # 6000 tavua + muu teksti > 6000
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(PERUS + taytto)


class KieltosanaTesti(Pohja):
    def lisaa(self, rivi):
        teksti = PERUS.replace("- Valmistua.\n", f"- Valmistua.\n{rivi}\n")
        return self.lataa(teksti)

    def test_kieltosanat_poistetaan_ja_varoitus_sisaltaa_vain_rivinumeron(self):
        sana_rivit = ["token on abc", "Oma API-avain on x", "key: 123", "PASSWORD hunter2", "salasana on kissa",
                      "salasanan vaihto", "tunnus tonyw", "tunnukset ja muut", "tunnuksia on", "sahkoposti: a", "S\u00e4hk\u00f6postini on",
                      "ota yhteytta a.b@example.com", "palvelin 192.0.2.21 ja portti", "hetu 131052-308T"]
        for rivi in sana_rivit:
            teksti, varoitukset = self.lisaa(rivi)
            self.assertNotIn(rivi, teksti, msg=rivi)
            self.assertEqual(varoitukset, ["rivi 7 poistettu"], msg=rivi)
            self.assertRegex(varoitukset[0], r"^rivi \d+ poistettu$")
            self.assertIn("- Valmistua.", teksti)                          # muut rivit sailyvat

    def test_kirjainkoko_ei_vaikuta(self):
        for rivi in ("TOKEN", "Token", "tOkEn", "aPi", "KEY", "SALASANA", "Tunnus"):
            _, varoitukset = self.lisaa(f"rivi: {rivi} tassa")
            self.assertEqual(len(varoitukset), 1, msg=rivi)

    def test_sanarajat_oikeita_sanoja_ei_poisteta(self):
        for rivi in ("apina ja keyboard", "tokenizer-kirjasto", "capital ja therapy", "versio 1.2.3", "3/2028 ja 2026-10-13",
                     "osoite 10.1.2 on versio", "kello 04:30"):
            teksti, varoitukset = self.lisaa(rivi)
            self.assertIn(rivi, teksti, msg=rivi)
            self.assertEqual(varoitukset, [], msg=rivi)

    def test_usea_rivi_ja_alkuperaiset_rivinumerot(self):
        teksti = PERUS.replace("## tyyli\n", "## tyyli\nsalasana\n").replace("## rajat\n", "## rajat\nip 198.51.100.1\n")
        puhdas, varoitukset = self.lataa(teksti)
        numerot = [int(re.search(r"\d+", v).group()) for v in varoitukset]
        alkup = teksti.splitlines()
        self.assertEqual([alkup[n - 1] for n in numerot], ["salasana", "ip 198.51.100.1"])
        self.assertNotIn("salasana", puhdas)
        self.assertNotIn("198.51.100.1", puhdas)

    def test_otsikon_tai_etuosan_kielletty_rivi_poistetaan_ja_johtaa_virheeseen(self):
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(PERUS.replace("versio: 1", "versio: token"))
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(PERUS.replace("## koulu", "## koulu token"))             # otsikko poistuu -> osio puuttuu

    def test_varoitukset_eivat_sisalla_poistettua_sisaltoa(self):
        _, varoitukset = self.lisaa("salasana on SALAINEN123")
        self.assertNotIn("SALAINEN123", " ".join(varoitukset))


class RakenneTesti(Pohja):
    def test_puuttuva_osio(self):
        with self.assertRaises(pr.ProfiiliVirhe) as ctx:
            self.lataa(PERUS.replace("## koulu\ntyyppi: ohjelmistokehittajakoulutus\n", ""))
        self.assertIn("koulu", str(ctx.exception))
        for osio in pr.PAKOLLISET_OSIOT:
            with self.assertRaises(pr.ProfiiliVirhe, msg=osio):
                self.lataa(re.sub(rf"(?m)^## {osio}$", "## muu", PERUS))

    def test_osion_nimi_kirjainkoosta_riippumaton(self):
        _, varoitukset = self.lataa(PERUS.replace("## koulu", "## Koulu"))
        self.assertEqual(varoitukset, [])

    def test_puuttuva_etuosa_tai_kentta(self):
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(PERUS.split("---\n", 2)[2])                              # ei etuosaa
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(PERUS.replace("versio: 1\n", ""))
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(PERUS.replace("paivitetty: 2026-10-13\n", ""))
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(PERUS.replace("---\n## tavoitteet", "## tavoitteet"))    # etuosa ei sulkeudu
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(PERUS.replace("2026-10-13", "13.10.2026"))

    def test_osio_etuosan_sisalla_ei_laske(self):
        sisalla = "---\nversio: 1\npaivitetty: 2026-10-13\n## tavoitteet\n---\n## prioriteetit\n## projektit\n## koulu\n## tyyli\n## rajat\n"
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(sisalla)


class PolkuTesti(Pohja):
    def test_sallitun_ulkopuolinen_polku(self):
        for polku in ("/etc/passwd", "/opt/agentscope/api_key.txt", str(self.hakemisto / ".." / "muu.md"),
                      str(self.hakemisto) + "-ei/p.md"):
            with self.assertRaises(pr.ProfiiliVirhe, msg=polku):
                pr.lataa_profiili(polku, nyt=NYT)

    def test_symlink_ulos_sallitusta_hylataan(self):
        ulko = Path(self.tmp.name) / "ulko.md"
        ulko.write_text(PERUS, encoding="utf-8")
        (self.hakemisto / "linkki.md").symlink_to(ulko)
        with self.assertRaises(pr.ProfiiliVirhe):
            pr.lataa_profiili(self.hakemisto / "linkki.md", nyt=NYT)

    def test_virhe_ei_vuoda_polkua_tai_sisaltoa(self):
        try:
            pr.lataa_profiili("/etc/passwd", nyt=NYT)
        except pr.ProfiiliVirhe as e:
            self.assertNotIn("passwd", str(e))


class PaivaysTesti(Pohja):
    def test_yli_30_paivaa_vanha_antaa_varoituksen(self):
        _, v = self.lataa(PERUS.replace("2026-10-13", "2026-09-13"))             # 31 pv vanha
        self.assertEqual(len(v), 1)
        self.assertIn("vanhentunut", v[0])
        self.assertIn("31 pv", v[0])

    def test_tasan_30_paivaa_ei_varoitusta(self):
        _, v = self.lataa(PERUS.replace("2026-10-13", "2026-09-14"))             # 30 pv
        self.assertEqual(v, [])

    def test_tuore_ja_tulevaisuus_ei_varoitusta(self):
        self.assertEqual(self.lataa(PERUS)[1], [])
        self.assertEqual(self.lataa(PERUS.replace("2026-10-13", "2026-10-20"))[1], [])

    def test_vanha_ja_kieltosana_antavat_molemmat(self):
        teksti = PERUS.replace("2026-10-13", "2026-01-01").replace("- Valmistua.", "- Valmistua.\ntoken")
        _, v = self.lataa(teksti)
        self.assertEqual(len(v), 2)


class LukukelvotonTesti(Pohja):
    def test_puuttuva_tiedosto(self):
        with self.assertRaises(pr.ProfiiliVirhe):
            pr.lataa_profiili(self.hakemisto / "ei-ole.md", nyt=NYT)

    def test_hakemisto_ei_ole_tiedosto(self):
        (self.hakemisto / "kansio").mkdir()
        with self.assertRaises(pr.ProfiiliVirhe):
            pr.lataa_profiili(self.hakemisto / "kansio", nyt=NYT)

    def test_ei_utf8(self):
        with self.assertRaises(pr.ProfiiliVirhe):
            self.lataa(b"---\n\xff\xfe\n---\n")

    def test_lukuvirhe_nostaa_profiilivirheen_eika_jatka(self):
        polku = self.kirjoita(PERUS)
        with mock.patch("builtins.open", side_effect=PermissionError("x")):
            with self.assertRaises(pr.ProfiiliVirhe):
                pr.lataa_profiili(polku, nyt=NYT)


class EiKirjoitaTesti(Pohja):
    def test_tiedosto_ja_hakemisto_ennallaan_latauksen_jalkeen(self):
        polku = self.kirjoita(PERUS.replace("- Valmistua.", "- Valmistua.\ntoken x"))
        ennen = (polku.read_bytes(), os.stat(polku).st_mtime_ns, sorted(os.listdir(self.hakemisto)))
        pr.lataa_profiili(polku, nyt=NYT)
        self.assertEqual((polku.read_bytes(), os.stat(polku).st_mtime_ns, sorted(os.listdir(self.hakemisto))), ennen)

    def test_lahdekoodissa_ei_kirjoitusta(self):
        lahde = (ROOT / "profiili.py").read_text(encoding="utf-8")
        for kielletty in ("write_text", "write_bytes", ".write(", "unlink", "rename", "os.replace", "rmtree", '"w"', "'w'", '"a"', '"wb"'):
            self.assertNotIn(kielletty, lahde)


if __name__ == "__main__":
    unittest.main()
