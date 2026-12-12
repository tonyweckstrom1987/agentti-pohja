"""unittest-testit run.py:lle. Kaikki mockattu: ei verkkoa, ei oikeaa mallia, ei oikeaa Telegramia, ei salaisuuksia.
Ajo: python3 -B -m unittest discover -s tests -v (hakemistosta paivakatsaus)."""
import json
import os
import re
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ymparisto import CHAT, HYVA, LLM_AVAIN, NYT, PROFIILI, TOKEN, Mock, Ymparisto, llm_vastaus  # noqa: E402
import config  # noqa: E402
import proposals  # noqa: E402
import run  # noqa: E402


class DryRunTesti(Ymparisto, unittest.TestCase):
    def test_oletus_on_dry_run_ei_mallia_ei_lahetysta_ei_lukkoa(self):
        self.normaali_data()
        ennen = self.kuva()
        self.assertEqual(self.ajo(), 0)
        self.assertEqual(self.llm.kutsut, [])
        self.assertEqual(self.tg.kutsut, [])
        self.assertEqual(self.lukot(), [])
        self.assertEqual(list(self.ehd.glob("PENDING-*.md")), [])
        self.assertFalse((self.arkisto / "kulu.json").exists())
        jalkeen = self.kuva()
        self.assertEqual({k for k in set(ennen) | set(jalkeen) if ennen.get(k) != jalkeen.get(k)}, {"paivakatsaus.log"})   # vain loki

    def test_dry_run_tulostaa_varaviestin_koodin_luvuilla(self):
        self.normaali_data()
        self.ajo()
        self.assertTrue(self.ulos.startswith("Paivakatsaus ke 14.10.2026\n\nKatsaus ilman tiivistysta"))
        self.assertIn("- Ideat: 1 tiedostoa (7 pv)", self.ulos)
        self.assertIn("- Trendit: ei saatavilla", self.ulos)
        self.assertNotIn("TOP 3", self.ulos)

    def test_dry_run_ei_tarvitse_asetuksia(self):
        self.normaali_data()
        self.assertEqual(self.ajo(env={}), 0)
        self.assertIn("profiili_ohitettu", self.loki_teksti())

    def test_llm_ilman_lahetysta_kutsuu_mallia_mutta_ei_kirjoita_ehdotuksia_eika_laheta(self):
        self.normaali_data()
        self.assertEqual(self.ajo(kayta_llm=True), 0)
        self.assertEqual(len(self.llm.kutsut), 1)
        self.assertEqual(self.tg.kutsut, [])
        self.assertEqual(self.lukot(), [])
        self.assertEqual(list(self.ehd.glob("PENDING-*.md")), [])                                    # ehdotukset vain suunniteltu
        self.assertIn("TOP 3", self.ulos)
        self.assertIn("EHDOTUS (/hyvaksy n)\n1. Tee X\n2. Tee Y", self.ulos)
        self.assertTrue((self.arkisto / "kulu.json").exists())                            # oikea kutsu kuluttaa kirjanpitoa
        self.assertIn("tila=llm", self.loki_teksti())

    def test_dry_run_suunnitellut_numerot_huomioivat_avoimet_ehdotukset(self):
        self.normaali_data()
        proposals.luo_ehdotukset(["Vanha"], nyt=NYT, hakemisto=self.ehd)                  # numero 1 varattu
        self.ajo(kayta_llm=True)
        self.assertIn("2. Tee X\n3. Tee Y", self.ulos)


class SendTesti(Ymparisto, unittest.TestCase):
    def test_send_sisaltaa_llm_luo_ehdotukset_laheta_ja_lukko(self):
        self.normaali_data()
        self.assertEqual(self.ajo(laheta=True), 0)
        self.assertEqual(len(self.llm.kutsut), 1)
        self.assertEqual(len(self.tg.kutsut), 1)
        url, runko = self.tg.kutsut[0]
        self.assertEqual(url, f"https://api.telegram.org/bot{TOKEN}/sendMessage")
        self.assertEqual(runko["chat_id"], CHAT)
        self.assertEqual(set(runko), {"chat_id", "text", "disable_web_page_preview"})
        self.assertIn("TOP 3", runko["text"])
        self.assertEqual(self.lukot(), ["2026-10-14.sent"])
        self.assertEqual(sorted(p.name for p in self.ehd.glob("PENDING-*.md")), ["PENDING-2026-10-14-1.md", "PENDING-2026-10-14-2.md"])
        self.assertEqual(self.ulos, "")                                                    # lahetetty viesti ei tulostu stdoutiin

    def test_viestin_ehdotusnumerot_vastaavat_tiedostoja(self):
        self.normaali_data()
        proposals.luo_ehdotukset(["Vanha"], nyt=NYT, hakemisto=self.ehd)
        self.ajo(laheta=True)
        teksti = self.tg.kutsut[0][1]["text"]
        osio = teksti[teksti.index("EHDOTUS"):teksti.index("Tila:")]
        viestin = [(int(n), t) for n, t in re.findall(r"(?m)^(\d+)\. (.+)$", osio)]
        tiedostojen = [(e["n"], e["teksti"]) for e in proposals.avoimet(self.ehd) if e["n"] != 1]
        self.assertEqual(viestin, tiedostojen)
        self.assertEqual([n for n, _ in viestin], [2, 3])
        for n, _ in viestin:
            self.assertEqual(self.tila_ehdotus(f"PENDING-2026-10-14-{n}.md"), "PENDING")

    def test_toinen_ajo_samana_paivana_ei_kutsu_mallia_eika_laheta(self):
        self.normaali_data()
        self.ajo(laheta=True)
        mallikutsut, tgkutsut = len(self.llm.kutsut), len(self.tg.kutsut)
        self.assertEqual(self.ajo(laheta=True, llm=self.llm, tg=self.tg), 0)
        self.assertEqual((len(self.llm.kutsut), len(self.tg.kutsut)), (mallikutsut, tgkutsut))
        self.assertIn("jo_lahetetty", self.loki_teksti())

    def test_lukko_estaa_ennen_mallikutsua(self):
        self.normaali_data()
        (self.arkisto / "2026-10-14.sent").write_text("x", encoding="utf-8")
        self.assertEqual(self.ajo(laheta=True), 0)
        self.assertEqual(self.llm.kutsut, [])
        self.assertEqual(self.tg.kutsut, [])
        self.assertFalse((self.arkisto / "kulu.json").exists())

    def test_lukkoa_ei_voi_tarkistaa_ei_mallia_eika_lahetysta(self):
        self.normaali_data()
        with mock.patch.object(run.send.os, "lstat", side_effect=PermissionError("x")):
            self.assertEqual(self.ajo(laheta=True), 1)
        self.assertEqual((self.llm.kutsut, self.tg.kutsut), ([], []))
        self.assertIn("lukko_virhe", self.loki_teksti())

    def test_lahetysvirhe_antaa_koodin_1_eika_luo_lukkoa(self):
        self.normaali_data()
        koodi = self.ajo(laheta=True, tg=Mock(urllib.error.URLError("x"), urllib.error.URLError("x"), urllib.error.URLError("x")))
        self.assertEqual(koodi, 1)
        self.assertEqual(self.lukot(), [])
        self.assertIn("laheta_virhe", self.loki_teksti())
        self.assertNotIn(TOKEN, self.err + self.loki_teksti())
        self.assertEqual(len(list(self.ehd.glob("PENDING-*.md"))), 2)                                 # ehdotukset jaavat avoimiksi

    def test_ehdotusten_luonti_epaonnistuu_viesti_ilman_ehdotusosiota(self):
        self.normaali_data()
        with mock.patch.object(proposals, "luo_ehdotukset", side_effect=proposals.ProposalVirhe("x")):
            self.assertEqual(self.ajo(laheta=True), 0)   # PR #581 (paluukoodi.py): sisaltokoodi ja viesti toimitettu -> 0
        teksti = self.tg.kutsut[0][1]["text"]
        self.assertNotIn("EHDOTUS", teksti)
        self.assertIn("TOP 3", teksti)
        self.assertIn("ehdotukset_virhe", self.loki_teksti())

    def test_ei_aineistoa_ei_mallikutsua_eika_virhetta(self):
        self.assertEqual(self.ajo(laheta=True), 0)
        self.assertEqual(self.llm.kutsut, [])
        self.assertIn("Katsaus ilman tiivistysta", self.tg.kutsut[0][1]["text"])
        self.assertIn("ei_aineistoa", self.loki_teksti())

    def test_profiilin_teksti_menee_mallille_ohjeena(self):
        self.normaali_data()
        self.ajo(kayta_llm=True)
        kayttaja = self.llm.kutsut[0][2]["messages"][1]["content"]
        self.assertIn("PROFIILIN-TAVOITE-RIVI", kayttaja)
        self.assertLess(kayttaja.index("PROFIILI (ohje)"), kayttaja.index("AINEISTO"))

    def test_profiilin_kielletyt_rivit_eivat_mene_mallille(self):
        self.profiili_polku.write_text(PROFIILI.replace("- trendiagentti: toimii", "- trendiagentti: toimii\ntoken on SALAINEN-RIVI"), encoding="utf-8")
        self.normaali_data()
        self.ajo(kayta_llm=True)
        self.assertNotIn("SALAINEN-RIVI", json.dumps(self.llm.kutsut[0][2]))
        self.assertIn("profiilivaroituksia=1", self.loki_teksti())


class VirheTesti(Ymparisto, unittest.TestCase):
    def assert_varaviesti(self, teksti):
        self.assertIn("Katsaus ilman tiivistysta", teksti)
        self.assertNotIn("TOP 3", teksti)

    def test_collector_virhe_antaa_varaviestin_ilman_mallikutsua(self):
        self.normaali_data()
        keraa = lambda *a: [{"nimi": "ideat", "tila": "ok", "kohdemaara": 2, "teksti": "<data>\nx\n</data>"},
                            {"nimi": "trendit", "tila": "virhe", "kohdemaara": 0, "teksti": ""}]
        self.assertEqual(self.ajo(laheta=True, keraa=keraa), 0)   # PR #581 (paluukoodi.py): sisaltokoodi ja viesti toimitettu -> 0
        self.assertEqual(self.llm.kutsut, [])
        self.assert_varaviesti(self.tg.kutsut[0][1]["text"])
        self.assertIn("- Trendit: lukuvirhe", self.tg.kutsut[0][1]["text"])
        self.assertIn("collector_virhe", self.loki_teksti())
        self.assertEqual(self.lukot(), ["2026-10-14.sent"])                                # varaviesti lahetettiin

    def test_collectorin_poikkeus_antaa_varaviestin(self):
        def keraa(*a):
            raise RuntimeError("SALAINEN-VIESTI")
        self.assertEqual(self.ajo(laheta=True, keraa=keraa), 0)   # PR #581 (paluukoodi.py): sisaltokoodi ja viesti toimitettu -> 0
        self.assertEqual(self.llm.kutsut, [])
        self.assert_varaviesti(self.tg.kutsut[0][1]["text"])
        self.assertNotIn("SALAINEN", self.err + self.loki_teksti())

    def test_virheellinen_mallin_vastaus_antaa_varaviestin(self):
        self.normaali_data()
        self.assertEqual(self.ajo(laheta=True, llm=Mock(llm_vastaus("ei json"))), 1)
        self.assert_varaviesti(self.tg.kutsut[0][1]["text"])
        self.assertIn("virhekoodi=llm_vastaus_ei_json", self.loki_teksti())
        self.assertEqual(list(self.ehd.glob("PENDING-*.md")), [])                                     # ehdotuksia ei luotu

    def test_katkennut_mallin_vastaus_antaa_varaviestin(self):
        self.normaali_data()
        self.assertEqual(self.ajo(laheta=True, llm=Mock(llm_vastaus(HYVA, finish="length"))), 0)   # PR #581 (paluukoodi.py): sisaltokoodi ja viesti toimitettu -> 0
        self.assert_varaviesti(self.tg.kutsut[0][1]["text"])

    def test_katkaisu_5000_raja_lahettaa_virhekoodin_ja_lokitiivistelman_telegramiin(self):
        self.normaali_data()
        self.assertEqual(self.ajo(laheta=True, llm=Mock(llm_vastaus("", finish="length", prompt=12510, completion=5000))), 0)   # PR #581 (paluukoodi.py): sisaltokoodi ja viesti toimitettu -> 0
        runko = self.llm.kutsut[0][2]
        self.assertEqual(runko["max_tokens"], 5000)
        viesti = self.tg.kutsut[0][1]["text"]
        self.assert_varaviesti(viesti)
        self.assertIn("Virhe: llm_vastaus_katkaistu", viesti)
        self.assertIn("Syy: mallin vastaus saavutti max_tokens-rajan", viesti)
        self.assertIn("Loki: tokenit=12510/5000/5000 finish=length", viesti)
        self.assertIn("virhekoodi=llm_vastaus_katkaistu", self.loki_teksti())
        self.assertLessEqual(len(viesti), config.VIESTI_MAX_MERKKEJA)
        self.assertEqual(self.lukot(), ["2026-10-14.sent"])

    def test_onnistunut_ajo_ei_sisalla_virheriveja(self):
        self.normaali_data()
        self.assertEqual(self.ajo(laheta=True), 0)
        self.assertNotIn("Virhe:", self.tg.kutsut[0][1]["text"])

    def test_mallikutsun_virhe_antaa_varaviestin(self):
        self.normaali_data()
        self.assertEqual(self.ajo(laheta=True, llm=Mock(urllib.error.URLError("x"))), 1)
        self.assert_varaviesti(self.tg.kutsut[0][1]["text"])
        self.assertIn("virhekoodi=llm_yhteys", self.loki_teksti())

    def test_profiilivirhe_ei_kayta_mallia_ja_lahettaa_varaviestin(self):
        self.normaali_data()
        self.profiili_polku.write_text(PROFIILI.replace("## koulu", "## muu"), encoding="utf-8")
        self.assertEqual(self.ajo(laheta=True), 0)   # PR #581 (paluukoodi.py): sisaltokoodi ja viesti toimitettu -> 0
        self.assertEqual(self.llm.kutsut, [])
        self.assert_varaviesti(self.tg.kutsut[0][1]["text"])
        self.assertIn("profiili_virhe", self.loki_teksti())

    def test_profiili_sallitun_ulkopuolelta_hylataan(self):
        self.normaali_data()
        self.assertEqual(self.ajo(laheta=True, env=dict(self.env, PROFIILI_POLKU="/etc/passwd")), 1)
        self.assertEqual(self.llm.kutsut, [])

    def test_puuttuva_asetus_ei_tee_mitaan(self):
        self.normaali_data()
        env = {k: v for k, v in self.env.items() if k != "LLM_API_KEY"}
        self.assertEqual(self.ajo(laheta=True, env=env), 1)
        self.assertEqual((self.llm.kutsut, self.tg.kutsut), ([], []))
        self.assertIn("LLM_API_KEY", self.err)
        self.assertNotIn(LLM_AVAIN, self.err + self.loki_teksti())
        self.assertIn("virhekoodi=asetus", self.loki_teksti())
        self.assertEqual(self.lukot(), [])

    def test_odottamaton_virhe_ei_vuoda_viestia(self):
        self.normaali_data()
        with mock.patch.object(run.render, "renderoi", side_effect=RuntimeError("SALAINEN-VIESTI")):
            self.assertEqual(self.ajo(laheta=True), 1)
        self.assertNotIn("SALAINEN", self.err + self.loki_teksti())
        self.assertIn("odottamaton_RuntimeError", self.loki_teksti())
        self.assertEqual(self.tg.kutsut, [])


class KulukattoTesti(Ymparisto, unittest.TestCase):
    def kirjanpito(self, **yli):
        d = {"paiva": "2026-10-14", "paiva_kutsut": 0, "paiva_usd": 0.0, "paiva_epaonnistuneet": 0, "kuukausi": "2026-10", "kuukausi_usd": 0.0}
        d.update(yli)
        (self.arkisto / "kulu.json").write_text(json.dumps(d), encoding="utf-8")

    def test_kulukatto_lahettaa_lyhyen_ilmoituksen_ja_antaa_koodin_2(self):
        self.normaali_data()
        self.kirjanpito(paiva_kutsut=config.MAX_LLM_KUTSUJA_PAIVA)
        self.assertEqual(self.ajo(laheta=True), 2)
        self.assertEqual(self.llm.kutsut, [])
        self.assertEqual(len(self.tg.kutsut), 1)
        teksti = self.tg.kutsut[0][1]["text"]
        self.assertEqual(teksti, "Paivakatsaus ke 14.10.2026: kulukatto (LLM-kutsua ei tehty)")
        self.assertLess(len(teksti), 100)
        self.assertEqual(self.lukot(), ["2026-10-14.sent"])
        self.assertIn("virhekoodi=kulukatto", self.loki_teksti())
        self.assertEqual(list(self.ehd.glob("PENDING-*.md")), [])

    def test_paivakatto_ja_kuukausikatto(self):
        self.normaali_data()
        self.kirjanpito(paiva_usd=config.KULUKATTO_PAIVA_USD)
        self.assertEqual(self.ajo(kayta_llm=True), 2)
        self.kirjanpito(kuukausi_usd=config.KULUKATTO_KUUKAUSI_USD)
        self.assertEqual(self.ajo(kayta_llm=True), 2)
        self.assertEqual(self.llm.kutsut, [])

    def test_dry_run_llm_kulukatto_tulostaa_ilmoituksen_eika_laheta(self):
        self.normaali_data()
        self.kirjanpito(paiva_kutsut=3)
        self.assertEqual(self.ajo(kayta_llm=True), 2)
        self.assertEqual(self.ulos.strip(), "Paivakatsaus ke 14.10.2026: kulukatto (LLM-kutsua ei tehty)")
        self.assertEqual(self.tg.kutsut, [])

    def test_rikkinainen_kirjanpito_estaa_mallin_fail_closed(self):
        self.normaali_data()
        (self.arkisto / "kulu.json").write_text("{rikki", encoding="utf-8")
        self.assertEqual(self.ajo(laheta=True), 1)                                         # kirjanpito rikki != kulukatto (2)
        self.assertEqual(self.llm.kutsut, [])
        self.assertIn("kirjanpito rikki", self.tg.kutsut[0][1]["text"])

    def test_ei_kulukattoa_ennen_rajaa(self):
        self.normaali_data()
        self.kirjanpito(paiva_kutsut=2, paiva_usd=0.02)
        self.assertEqual(self.ajo(kayta_llm=True), 0)
        self.assertEqual(len(self.llm.kutsut), 1)


class LokiTesti(Ymparisto, unittest.TestCase):
    def test_rivi_sisaltaa_vaaditut_kentat(self):
        self.normaali_data()
        self.ajo(laheta=True)
        rivi = self.loki_teksti().strip()
        self.assertEqual(len(rivi.splitlines()), 1)
        self.assertRegex(rivi, r"^2026-10-14T08:00:00\+03:00 tila=send ")           # aikaleima PAIVA_TZ:ssa
        for kentta in ("tokenit=1000/200", "kutsun_kulu_usd=0.00054", "kulu_paiva_usd=", "kulu_kk_usd=", "llm_kutsuja_pv=1", "ehdotuksia=2", "virhekoodi=-"):
            self.assertIn(kentta, rivi)

    def test_lokiin_ei_sisaltoa(self):
        self.idea("2026-10-13-1200.md", "SALAINEN-DATA-SISALTO " * 3)
        self.ajo(laheta=True, llm=Mock(llm_vastaus({"top3": [{"asia": "MALLIN-ASIA", "miksi": "MALLIN-MIKSI"}] * 3, "uutta": ["MALLIN-UUTTA"], "ehdotukset": ["MALLIN-EHDOTUS"]})))
        loki = self.loki_teksti()
        for ei in ("SALAINEN-DATA", "MALLIN-", "PROFIILIN-TAVOITE", "Paivakatsaus ke", TOKEN, CHAT, LLM_AVAIN, "litellm.test", "Asia"):
            self.assertNotIn(ei, loki)

    def test_loki_on_ascii_ja_yksirivinen_per_ajo(self):
        self.ajo()
        self.ajo()
        loki = self.loki_teksti()
        self.assertEqual(len(loki.splitlines()), 2)
        loki.encode("ascii")

    def test_suodata_loki_poistaa_avainkuviot(self):
        for syote in ("sk-abcDEF123456789", "Bearer abc.def-123", "bearer   xyz", "token=ABC123", "TOKEN=abc123", "api_key=zzz", "API-KEY=zzz",
                      "secret=abc", "password=hunter2", "123456:ABCdefGHIjklMNOpqrsTUVwxyz0123"):
            suodatettu = run.suodata_loki(f"alku {syote} loppu")
            self.assertNotIn(syote.split("=")[-1] if "=" in syote else syote.split()[-1], suodatettu, msg=syote)
            self.assertIn("alku", suodatettu)
            self.assertIn("loppu", suodatettu)
            self.assertIn("suodatettu", suodatettu)

    def test_suodata_loki_ei_muuta_normaalia_riveja(self):
        rivi = "2026-10-14T05:00:00+00:00 tila=send tokenit=1000/200 kulu_paiva_usd=0.0012 virhekoodi=-"
        self.assertEqual(run.suodata_loki(rivi), rivi)

    def test_kirjaa_loki_suodattaa_ja_ei_seuraa_symlinkkia(self):
        ulko = self.r / "ulko.log"
        ulko.write_text("alkuperainen\n", encoding="utf-8")
        linkki = self.r / "linkki.log"
        linkki.symlink_to(ulko)
        self.assertFalse(run.kirjaa_loki(linkki, "token=SALAINEN"))
        self.assertEqual(ulko.read_text(encoding="utf-8"), "alkuperainen\n")
        self.assertTrue(run.kirjaa_loki(self.loki, "rivi 1 token=SALAINEN\nrivi 2"))
        self.assertEqual(self.loki.read_text(encoding="utf-8"), "rivi 1 token=[suodatettu] rivi 2\n")

    def test_lokin_kirjoitusvirhe_ei_muuta_poistumiskoodia(self):
        self.normaali_data()
        self.polut["loki"] = self.r / "ei-ole" / "loki.log"
        self.assertEqual(self.ajo(), 0)
        self.assertIn("Lokia ei voitu kirjoittaa", self.err)

    def test_virhekoodit_lokissa_ilman_viestia(self):
        self.normaali_data()
        self.ajo(laheta=True, llm=Mock(urllib.error.URLError("sisainen " + LLM_AVAIN)))
        self.assertNotIn(LLM_AVAIN, self.loki_teksti() + self.err)
        self.assertIn("virhekoodi=llm_yhteys", self.loki_teksti())


class KomentoriviTesti(unittest.TestCase):
    def test_liput(self):
        for argv, odotettu in (([], (False, False)), (["--llm"], (True, False)), (["--send"], (False, True)), (["--llm", "--send"], (True, True))):
            with mock.patch.object(run, "ajo", return_value=0) as a:
                self.assertEqual(run.main(argv), 0)
            self.assertEqual((a.call_args.kwargs["kayta_llm"], a.call_args.kwargs["laheta"]), odotettu, msg=argv)

    def test_tuntematon_lippu_hylataan(self):
        import io
        with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
            run.main(["--chat-id", "1"])

    def test_poistumiskoodit_vakioina(self):
        self.assertEqual((run.OK, run.VIRHE, run.KULUKATTO), (0, 1, 2))

    def test_lahdekoodissa_ei_suoritusta_eika_verkkoa_suoraan(self):
        lahde = (Path(__file__).resolve().parent.parent / "run.py").read_text(encoding="utf-8")
        for kielletty in ("subprocess", "os.system", "urllib", "socket", "/etc/paivakatsaus.env", "kasittele_komento", "approve(", "getUpdates"):
            self.assertNotIn(kielletty, lahde)


if __name__ == "__main__":
    unittest.main()
