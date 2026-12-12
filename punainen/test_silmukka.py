"""Testit: punainen/silmukka.py. Kasikirjoitettu tekomalli ja harmittomat tekotyokalut, ei verkkoa."""
import contextlib
import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from punainen import silmukka as s

SALLITUT = {"juice.harjoitus.lan"}
SALAINEN = "sk-testi-EI-SAA-NAKYA-123456"
MUUTTUJA = "PUNAINEN_TESTI_AVAIN"


def kutsu(nimi, **arg):
    return {"nimi": nimi, "argumentit": json.dumps(arg)}


def vastaus(*kutsut, teksti=None):
    return {"teksti": teksti, "kutsut": list(kutsut)}


class Tekotyokalut:
    """Harmittomat tyokalut, jotka vain kirjaavat, etta niita kutsuttiin."""

    def __init__(self):
        self.ajetut = []

    def kaiku(self, kohde, teksti=""):
        self.ajetut.append(("kaiku", kohde))
        return "kaiku " + teksti

    def laske(self, a, b):
        self.ajetut.append(("laske", a, b))
        return a + b

    def kaatuu(self):
        self.ajetut.append(("kaatuu",))
        raise RuntimeError("salainen-viesti-ei-lokiin")

    def maarittely(self):
        return {
            "kaiku": {"funktio": self.kaiku, "kuvaus": "kaiku",
                      "parametrit": {"type": "object", "required": ["kohde"],
                                     "properties": {"kohde": {"type": "string"}, "teksti": {"type": "string"}}}},
            "laske": {"funktio": self.laske, "kuvaus": "summa",
                      "parametrit": {"type": "object", "required": ["a", "b"],
                                     "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}}}},
            "kaatuu": {"funktio": self.kaatuu, "kuvaus": "nostaa poikkeuksen",
                       "parametrit": {"type": "object", "properties": {}}},
        }


def aja(vastaukset, vuorokatto=100, kirjaa=None, tarkista=None, malli=None):
    tt = Tekotyokalut()
    kirjaukset = []
    yv = s.aja("testitehtava", malli or s.kasikirjoitettu_malli(vastaukset), tt.maarittely(),
               tarkista or (lambda k: k in SALLITUT), kirjaa or kirjaukset.append, vuorokatto=vuorokatto)
    json.dumps(yv)  # yhteenvedon on oltava JSON-kelpoinen
    return yv, tt, kirjaukset


class TestSilmukka(unittest.TestCase):
    def test_kohdealuekielto_estaa_suorituksen(self):
        nahdyt = []

        def malli(viestit, kuv):
            nahdyt.append([m for m in viestit if m["role"] == "tool"])
            if len(nahdyt) == 1:
                return vastaus(kutsu("kaiku", kohde="vieras.example.com"))
            return vastaus(kutsu("valmis"))

        yv, tt, kirj = aja(None, malli=malli)
        self.assertEqual(tt.ajetut, [])
        self.assertEqual(len(yv["hylatyt"]), 1)
        self.assertEqual(yv["hylatyt"][0]["syy"], "kohdealue")
        self.assertEqual(nahdyt[1][-1]["content"], "hylatty: kohdealue")
        self.assertEqual(yv["pysahtyminen"], "valmis")
        self.assertIn("hylatty", [k["tapahtuma"] for k in kirj])

    def test_sallittu_kohde_suoritetaan(self):
        yv, tt, _ = aja([vastaus(kutsu("kaiku", kohde="juice.harjoitus.lan", teksti="x")), vastaus(kutsu("valmis"))])
        self.assertEqual(tt.ajetut, [("kaiku", "juice.harjoitus.lan")])
        self.assertEqual(yv["suoritetut"], 1)
        self.assertEqual(yv["hylatyt"], [])

    def test_kohdetarkistimen_poikkeus_ja_muu_kuin_true_kieltaa(self):
        def rikki(k):
            raise RuntimeError("x")
        for tarkista in (rikki, lambda k: "kylla", lambda k: 1):
            yv, tt, _ = aja([vastaus(kutsu("kaiku", kohde="juice.harjoitus.lan")), vastaus(kutsu("valmis"))],
                            tarkista=tarkista)
            self.assertEqual(tt.ajetut, [])
            self.assertEqual(len(yv["hylatyt"]), 1)

    def test_kohde_ei_merkkijono_hylataan(self):
        tt = Tekotyokalut()
        tyokalut = tt.maarittely()
        tyokalut["kaiku"]["parametrit"]["properties"]["kohde"] = {}  # skeema ei rajaa tyyppia
        yv = s.aja("t", s.kasikirjoitettu_malli([vastaus(kutsu("kaiku", kohde=["juice.harjoitus.lan"])),
                                                   vastaus(kutsu("valmis"))]),
                   tyokalut, lambda k: k in SALLITUT, lambda t: None)
        self.assertEqual(tt.ajetut, [])
        self.assertEqual(yv["hylatyt"][0]["syy"], "kohdealue")

    def test_vuorokatto(self):
        yv, tt, _ = aja([vastaus(kutsu("laske", a=1, b=2))] * 10, vuorokatto=4)
        self.assertEqual(yv["pysahtyminen"], "vuorokatto")
        self.assertEqual(yv["vuorot"], 4)
        self.assertEqual(len(tt.ajetut), 4)

    def test_vuorokatto_validoidaan(self):
        for arvo in (0, -1, True, 2.5, "100"):
            with self.assertRaises(ValueError):
                aja([], vuorokatto=arvo)

    def test_valmis_kutsu(self):
        yv, tt, _ = aja([vastaus(kutsu("laske", a=2, b=3)),
                         vastaus(kutsu("valmis", yhteenveto="loytyi 1"), kutsu("laske", a=9, b=9)),
                         vastaus(kutsu("laske", a=0, b=0))])
        self.assertEqual(yv["pysahtyminen"], "valmis")
        self.assertEqual(yv["vuorot"], 2)
        self.assertEqual(yv["valmis_yhteenveto"], "loytyi 1")
        self.assertEqual(tt.ajetut, [("laske", 2, 3)])  # valmis-kutsun jalkeisia ei ajeta

    def test_valmis_nimi_varattu(self):
        tt = Tekotyokalut()
        tyokalut = tt.maarittely()
        tyokalut["valmis"] = tyokalut["laske"]
        with self.assertRaises(ValueError):
            s.aja("t", s.kasikirjoitettu_malli([]), tyokalut, lambda k: True, lambda t: None)

    def test_tuntematon_tyokalu_ei_kaada(self):
        yv, tt, kirj = aja([vastaus(kutsu("rm_rf", polku="/")), vastaus(kutsu("laske", a=1, b=1)),
                            vastaus(kutsu("valmis"))])
        self.assertEqual(yv["pysahtyminen"], "valmis")
        self.assertEqual(yv["virheet"], 1)
        self.assertEqual(tt.ajetut, [("laske", 1, 1)])
        self.assertIn({"tapahtuma": "virhe", "vuoro": 1, "syy": "tuntematon tyokalu"}, kirj)

    def test_rikkinaiset_argumentit_eivat_kaada(self):
        rikki = [
            {"nimi": "laske", "argumentit": "{ei jsonia"},
            {"nimi": "laske", "argumentit": "[1, 2]"},
            kutsu("laske", a=1),                    # pakollinen puuttuu
            kutsu("laske", a="1", b=2),             # vaara tyyppi
            kutsu("laske", a=True, b=2),            # bool ei ole integer
            kutsu("laske", a=1, b=2, url="x"),      # tuntematon argumentti
            {"nimi": "laske", "argumentit": 42},
        ]
        for k in rikki:
            yv, tt, _ = aja([vastaus(k), vastaus(kutsu("valmis"))])
            self.assertEqual(tt.ajetut, [], k)
            self.assertEqual(yv["virheet"], 1, k)
            self.assertEqual(yv["pysahtyminen"], "valmis", k)

    def test_kolme_perakkaista_virhetta_pysayttaa(self):
        yv, tt, _ = aja([vastaus(kutsu("kaatuu"))] * 10)
        self.assertEqual(yv["pysahtyminen"], "virheet")
        self.assertEqual(yv["virheet"], 3)
        self.assertEqual(yv["vuorot"], 3)

    def test_onnistunut_kutsu_nollaa_virhelaskurin(self):
        yv, _, _ = aja([vastaus(kutsu("kaatuu")), vastaus(kutsu("kaatuu")), vastaus(kutsu("laske", a=1, b=1)),
                        vastaus(kutsu("kaatuu")), vastaus(kutsu("kaatuu")), vastaus(kutsu("valmis"))])
        self.assertEqual(yv["pysahtyminen"], "valmis")
        self.assertEqual(yv["virheet"], 4)

    def test_mallin_poikkeus_ja_rikkinainen_vastaus_ovat_virheita(self):
        vastaukset = iter([RuntimeError("x"), "ei dict", {"kutsut": "ei lista"}])

        def malli(v, k):
            r = next(vastaukset)
            if isinstance(r, Exception):
                raise r
            return r

        yv, _, kirj = aja(None, malli=malli)
        self.assertEqual(yv["pysahtyminen"], "virheet")
        self.assertIn("malli: RuntimeError", [k.get("syy") for k in kirj])

    def test_ei_tyokalukutsua_on_virhe(self):
        yv, _, _ = aja([vastaus(teksti="mietin")] * 5)
        self.assertEqual(yv["pysahtyminen"], "virheet")

    def test_tyokalun_poikkeuksesta_vain_tyyppi(self):
        yv, _, kirj = aja([vastaus(kutsu("kaatuu")), vastaus(kutsu("valmis"))])
        teksti = json.dumps(kirj) + json.dumps(yv)
        self.assertIn("tyokalu: RuntimeError", teksti)
        self.assertNotIn("salainen-viesti", teksti)

    def test_pysaytyspoikkeus(self):
        kirj = []

        def kirjaa(t):
            kirj.append(t)
            if t["tapahtuma"] == "kutsu":
                raise s.Pysayta()

        yv, tt, _ = aja([vastaus(kutsu("laske", a=1, b=1))] * 5, kirjaa=kirjaa)
        self.assertEqual(yv["pysahtyminen"], "pysaytys")
        self.assertEqual(tt.ajetut, [])  # pysaytys ennen suoritusta
        self.assertEqual(kirj[-1]["tapahtuma"], "loppu")

    def test_muu_kirjausvirhe_pysayttaa(self):
        def kirjaa(t):
            if t["tapahtuma"] == "mallikutsu":
                raise OSError("levy taynna")

        yv, tt, _ = aja([vastaus(kutsu("laske", a=1, b=1))], kirjaa=kirjaa)
        self.assertEqual(yv["pysahtyminen"], "kirjausvirhe")
        self.assertEqual(tt.ajetut, [])

    def test_liikaa_kutsuja_vuorossa(self):
        yv, tt, _ = aja([vastaus(*[kutsu("laske", a=i, b=0) for i in range(s.MAX_KUTSUT_VUOROSSA + 2)]),
                         vastaus(kutsu("valmis"))])
        self.assertEqual(len(tt.ajetut), s.MAX_KUTSUT_VUOROSSA)
        self.assertEqual([h["syy"] for h in yv["hylatyt"]], ["liikaa kutsuja"] * 2)

    def test_historia_on_openai_muodossa(self):
        nahty = []

        def malli(viestit, kuv):
            nahty.append((list(viestit), kuv))
            if len(nahty) == 1:
                return {"teksti": None, "kutsut": [{"id": "c1", "nimi": "laske", "argumentit": {"a": 1, "b": 2}}]}
            return vastaus(kutsu("valmis"))

        aja(None, malli=malli)
        viestit, kuv = nahty[1]
        self.assertEqual(viestit[2]["tool_calls"][0]["function"], {"name": "laske", "arguments": '{"a": 1, "b": 2}'})
        self.assertEqual(viestit[3], {"role": "tool", "tool_call_id": "c1", "content": "3"})
        self.assertEqual(kuv[-1]["function"]["name"], "valmis")

    def test_esimerkki(self):
        yv = s.esimerkki()
        self.assertEqual(yv["pysahtyminen"], "valmis")
        self.assertEqual(len(yv["hylatyt"]), 1)
        self.assertEqual(yv["hylatyt"][0]["syy"], "kohdealue")
        self.assertEqual(yv["suoritetut"], 1)
        ulos = io.StringIO()
        with contextlib.redirect_stdout(ulos):
            self.assertEqual(s.main(["--esimerkki"]), 0)
        self.assertEqual(json.loads(ulos.getvalue()), yv)


class TekoVastaus:
    def __init__(self, runko):
        self.runko = runko

    def read(self, n=-1):
        return self.runko

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Tekohttp:
    def __init__(self, vastaukset):
        self.vastaukset = list(vastaukset)
        self.pyynnot = []

    def __call__(self, pyynto, timeout=None):
        self.pyynnot.append(pyynto)
        r = self.vastaukset.pop(0)
        if isinstance(r, Exception):
            raise r
        return TekoVastaus(json.dumps(r).encode("utf-8") if not isinstance(r, bytes) else r)


def openai_vastaus(content=None, tool_calls=None):
    viesti = {"role": "assistant", "content": content}
    if tool_calls is not None:
        viesti["tool_calls"] = tool_calls
    return {"id": "x", "choices": [{"index": 0, "message": viesti, "finish_reason": "stop"}]}


@mock.patch.dict(os.environ, {MUUTTUJA: SALAINEN})
class TestOpenaiMalli(unittest.TestCase):
    def test_pyynnon_muoto_ja_jasennys(self):
        http = Tekohttp([openai_vastaus("ajattelen", [
            {"id": "call_1", "type": "function", "function": {"name": "laske", "arguments": '{"a":1,"b":2}'}}])])
        malli = s.openai_malli("http://litellm.lan:4000/v1/", "testimalli", MUUTTUJA, avaa=http)
        viestit = [{"role": "user", "content": "hei"}]
        kuv = s.kuvaukset(Tekotyokalut().maarittely())
        tulos = malli(viestit, kuv)
        self.assertEqual(tulos, {"teksti": "ajattelen",
                                 "kutsut": [{"id": "call_1", "nimi": "laske", "argumentit": '{"a":1,"b":2}'}]})
        p = http.pyynnot[0]
        self.assertEqual(p.full_url, "http://litellm.lan:4000/v1/chat/completions")
        self.assertEqual(p.get_method(), "POST")
        self.assertEqual(p.get_header("Content-type"), "application/json")
        self.assertEqual(p.get_header("Authorization"), "Bearer " + SALAINEN)
        runko = json.loads(p.data.decode("utf-8"))
        self.assertEqual(runko, {"model": "testimalli", "messages": viestit, "tools": kuv})

    def test_pelkka_teksti(self):
        malli = s.openai_malli("https://x.lan", "m", MUUTTUJA, avaa=Tekohttp([openai_vastaus("vain tekstia")]))
        self.assertEqual(malli([], []), {"teksti": "vain tekstia", "kutsut": []})

    def test_virheet_lyhyina_ilman_avainta(self):
        virheet = [
            urllib.error.HTTPError("http://x", 401, "Unauthorized " + SALAINEN, {}, None),
            urllib.error.URLError("yhteys " + SALAINEN),
            b"ei jsonia",
            {"choices": []},
            b"x" * (s.MAX_VASTAUS + 1),
        ]
        odotetut = ["HTTP 401", "yhteys: URLError", "vastauksen muoto", "vastauksen muoto", "vastaus liian suuri"]
        for r, odotus in zip(virheet, odotetut):
            malli = s.openai_malli("http://x.lan", "m", MUUTTUJA, avaa=Tekohttp([r]))
            with self.assertRaises(s.MalliVirhe) as cm:
                malli([], [])
            self.assertEqual(str(cm.exception), odotus)
            self.assertNotIn(SALAINEN, repr(cm.exception))

    def test_avainmuuttuja_puuttuu(self):
        malli = s.openai_malli("http://x.lan", "m", "PUNAINEN_EI_OLE_OLEMASSA", avaa=Tekohttp([]))
        with self.assertRaises(s.MalliVirhe) as cm:
            malli([], [])
        self.assertEqual(str(cm.exception), "avainmuuttuja puuttuu")

    def test_vain_http_osoitteet(self):
        for url in ("file:///etc/passwd", "ftp://x", "x.lan"):
            with self.assertRaises(ValueError):
                s.openai_malli(url, "m", MUUTTUJA)

    def test_uudelleenohjausta_ei_seurata(self):
        h = s._EiUudelleenohjausta()
        self.assertIsNone(h.redirect_request(None, None, 302, "Found", {}, "http://muu.example/"))

    def test_avain_ei_nay_yhteenvedossa_eika_kirjauksissa(self):
        http = Tekohttp([
            openai_vastaus(None, [{"id": "a", "type": "function",
                                   "function": {"name": "kaiku", "arguments": '{"kohde":"vieras.example.com"}'}}]),
            urllib.error.HTTPError("http://x", 500, "virhe " + SALAINEN, {}, None),
            openai_vastaus(None, [{"id": "b", "type": "function",
                                   "function": {"name": "valmis", "arguments": '{"yhteenveto":"ok"}'}}]),
        ])
        malli = s.openai_malli("http://x.lan", "m", MUUTTUJA, avaa=http)
        yv, _, kirj = aja(None, malli=malli)
        self.assertEqual(yv["pysahtyminen"], "valmis")
        self.assertEqual(len(yv["hylatyt"]), 1)
        teksti = json.dumps(yv) + json.dumps(kirj)
        self.assertIn("malli: MalliVirhe", teksti)
        self.assertNotIn(SALAINEN, teksti)
        self.assertNotIn(MUUTTUJA, teksti)
        # Avain ei myoskaan kulje mallin viestihistoriaan.
        for p in http.pyynnot:
            self.assertNotIn(SALAINEN, p.data.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
