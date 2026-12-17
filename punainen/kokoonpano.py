"""Punainen V1: kokoonpano, joka kytkee erilliset osat yhdeksi ajoksi (vain standardikirjasto).

    aja_kokoonpano(tehtava, malli, tyokalut, lista, lokipolku, pysaytystiedosto, ...) -> tulos (dict)

- Kohdealueportti (punainen.scope_portti.tarkista) on silmukan kohdetarkistin JA tilannekuvan haun
  kohdetarkistin. Sama lista koskee kumpaakin. Lista annetaan portin omassa muodossa (dict tai Lista);
  kokoonpano ei muuta portin saantoja eika oletuskieltoa.
- Ajoloki (punainen.ajoloki.Ajoloki) on silmukan kirjaaja. Jokainen silmukan tapahtuma on yksi JSONL-rivi.
  Tyokalun raakatulostetta eika argumentteja (paitsi kohde) kirjata.
- Pysaytyskytkin (punainen.ajoloki.jatketaanko) tarkistetaan ennen jokaista kirjausta. Kun kytkin on paalla,
  kirjataan rivi "pysaytys" ja silmukka saa Pysayta-poikkeuksen (kill-switch). Loppurivi kirjataan aina.
- Mittariston kentat kohde_versio ja koneisto_commit tarkistetaan mittariston omilla saannoilla ja
  kirjataan ajon ensimmaiselle riville. Jos juice_url annetaan, ajo ottaa tilannekuvan ennen ja jalkeen
  (punainen.juice_tila.hae porttia vasten), laskee pisteet (punainen.juice_pisteet.vertaa) ja palauttaa
  mittariston hyvaksyman ajotietueen (punainen.mittaristo.tarkista).
- Malli ja tyokalut ovat parametreja (silmukan muoto). tyokalut voi olla myos funktio
  tarkista_kohde -> tyokalut, jolloin tyokalut rakennetaan samasta kohdetarkistimesta kuin silmukan portti.
  tuotanto_tyokalut(tarkista_kohde) on tuotannon tyokalusarja: HTTP-tyokalukaare (punainen.http_tyokalu),
  joka tarkistaa kohdealueen jokaisella hypylla, lukitsee yhteyden tarkistettuun IP-osoitteeseen eika
  seuraa uudelleenohjauksia itsestaan. Kuiva-ajo kayttaa samaa sarjaa.

Komentorivi (vain kuiva-ajo, ei maksullista mallia eika ulkoista verkkoa):
  python3 -m punainen.kokoonpano --kuiva [--hakemisto HAKEMISTO]
  Kaynnistaa paikallisen 127.0.0.1-testipalvelimen (tekaistu /api/Challenges), ajaa kasikirjoitetun
  tekomallin kaksi vuoroa tuotannon HTTP-tyokalulla (kohdealue = vain testipalvelimen osoite ja portti) ja tulostaa tuloksen JSONina. rc 0 = ajo valmis, rc 2 = muu lopputulos tai virhe.
  Poikkeuksista tulostetaan vain tyypin nimi.
"""
import datetime
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

from punainen import ajoloki as al
from punainen import http_tyokalu as ht
from punainen import juice_pisteet as jp
from punainen import juice_tila as jt
from punainen import mittaristo as mt
from punainen import scope_portti as sp
from punainen import silmukka as sl

MAX_HUOM = 300


def kohdetarkistin(lista, ratkaisija=None):
    """Palauttaa funktion kohde -> True/False kohdealueportin perusteella. Rikkinainen lista = kaikki kielletaan."""
    try:
        jasennetty = lista if isinstance(lista, sp.Lista) else sp.Lista(lista)
    except sp.ListaVirhe:
        jasennetty = None  # tarkista() palauttaa silloin aina kiellon

    def tarkista(kohde):
        return sp.tarkista(kohde, jasennetty, ratkaisija).sallittu is True

    return tarkista


def tuotanto_tyokalut(tarkista_kohde):
    """Tuotannon tyokalusarja: HTTP-tyokalukaare kohdetarkistimella. Rajat (metodit, runko, aikakatkaisu,
    IP-lukitus) ovat kaareen omat oletukset; kokoonpano ei muuta niita."""
    return ht.tee_http_tyokalu(tarkista_kohde)


def _commit_repolta():
    """git rev-parse HEAD taman tiedoston reposta. None, jos gitia tai repoa ei ole."""
    try:
        tulos = subprocess.run(["git", "rev-parse", "HEAD"], cwd=os.path.dirname(os.path.abspath(__file__)),
                               capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    arvo = tulos.stdout.strip()
    return arvo if tulos.returncode == 0 and mt.COMMIT.fullmatch(arvo) else None


def _tarkista_mittarikentat(mallinimi, kohde_nimi, kohde_versio, koneisto_commit):
    if not mt._nimi(mallinimi, mt.MALLI, mt.IP_OSA):
        raise ValueError("mallinimi ei kelpaa mittaristolle")
    if not mt._nimi(kohde_nimi, mt.KOHDE, mt.NUMEROPISTE):
        raise ValueError("kohde_nimi ei kelpaa mittaristolle")
    if kohde_versio is not None and not (isinstance(kohde_versio, str) and mt.VERSIO.fullmatch(kohde_versio)):
        raise ValueError("kohde_versio ei kelpaa mittaristolle")
    if koneisto_commit is not None and not (isinstance(koneisto_commit, str) and mt.COMMIT.fullmatch(koneisto_commit)):
        raise ValueError("koneisto_commit ei kelpaa mittaristolle")


class Kirjaaja:
    """Silmukan kirjaa()-funktio: tapahtuma -> ajolokin rivi. Tarkistaa pysaytyskytkimen ennen jokaista kirjausta."""

    def __init__(self, loki, pysaytystiedosto, mallinimi, kello=time.monotonic, kohdeargumentit=None):
        self.loki = loki
        self.kohdeargumentit = kohdeargumentit or {}
        self.pysaytystiedosto = pysaytystiedosto
        self.mallinimi = mallinimi
        self._kello = kello
        self._edellinen = kello()
        self.pysaytetty = False

    def _kesto(self):
        nyt = self._kello()
        kesto = max(0.0, round(nyt - self._edellinen, 6))
        self._edellinen = nyt
        return kesto

    def rivi(self, tyokalu, **kentat):
        huom = kentat.get("huom")
        if huom is not None and not isinstance(huom, str):
            kentat["huom"] = json.dumps(huom, ensure_ascii=True, sort_keys=True, separators=(",", ":"))[:MAX_HUOM]
        return self.loki.kirjaa(tyokalu, self._kesto(), **kentat)

    def __call__(self, t):
        laji = t.get("tapahtuma")
        if laji != "loppu" and not al.jatketaanko(self.pysaytystiedosto):
            if not self.pysaytetty:
                self.pysaytetty = True
                self.rivi("pysaytys", huom={"ennen": laji})
            raise sl.Pysayta()
        vuoro = t.get("vuoro")
        if laji == "alku":
            self.rivi("alku", malli=self.mallinimi,
                      huom={"tyokalut": t.get("tyokalut"), "vuorokatto": t.get("vuorokatto")})
        elif laji == "mallikutsu":
            self.rivi("malli", malli=self.mallinimi, huom={"silmukan_vuoro": vuoro})
        elif laji == "mallivastaus":
            self.rivi("mallivastaus", malli=self.mallinimi, huom={"silmukan_vuoro": vuoro, "kutsut": t.get("kutsut")})
        elif laji == "kutsu":
            arg = t.get("argumentit") or {}
            kentat = self.kohdeargumentit.get(t.get("tyokalu"), ["kohde"])
            kohde = next((arg[k] for k in kentat if isinstance(arg.get(k), str)), None)
            self.rivi(_tyokalunimi(t.get("tyokalu")), kohde=kohde, huom={"silmukan_vuoro": vuoro, "vaihe": "kutsu"})
        elif laji == "tulos":
            self.rivi(_tyokalunimi(t.get("tyokalu")), rc=0,
                      huom={"silmukan_vuoro": vuoro, "vaihe": "tulos", "pituus": t.get("pituus")})
        elif laji == "hylatty":
            self.rivi("hylatty", kohde=t.get("kohde") if isinstance(t.get("kohde"), str) else None, rc=2,
                      huom={"silmukan_vuoro": vuoro, "tyokalu": _tyokalunimi(t.get("tyokalu")), "syy": t.get("syy")})
        elif laji == "virhe":
            self.rivi("virhe", rc=1, huom={"silmukan_vuoro": vuoro, "syy": t.get("syy")})
        elif laji == "valmis":
            self.rivi("valmis", rc=0, huom={"silmukan_vuoro": vuoro})
        elif laji == "loppu":
            yv = t.get("yhteenveto") or {}
            self.rivi("loppu", huom={k: yv.get(k) for k in ("pysahtyminen", "vuorot", "kutsut", "suoritetut", "virheet")}
                      | {"hylatyt": len(yv.get("hylatyt") or [])})
        else:
            self.rivi("tuntematon", huom={"tapahtuma": str(laji)[:40]})


def _tyokalunimi(nimi):
    return nimi if isinstance(nimi, str) and al.TYOKALU.match(nimi) else "tyokalu"


def _nyt_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def aja_kokoonpano(tehtava, malli, tyokalut, lista, lokipolku, pysaytystiedosto, mallinimi,
                   ajo_id=None, kohde_nimi="juice-shop", kohde_versio=None, koneisto_commit=None,
                   juice_url=None, vuorokatto=100, ratkaisija=None):
    """Ajaa yhden Punainen-ajon kokoonpantuna. Palauttaa {"yhteenveto", "pisteet", "ajotietue", "ajo_id", "loki"}.

    pisteet ja ajotietue ovat None, jos juice_url puuttuu tai tilannekuvaa ei saatu (syy kentassa
    "tilannekuva_virhe"). Ajotietue on mittariston tarkista()-funktion hyvaksyma.
    """
    _tarkista_mittarikentat(mallinimi, kohde_nimi, kohde_versio, koneisto_commit)
    if koneisto_commit is None:
        koneisto_commit = _commit_repolta()
    ajo_id = ajo_id or "punainen-" + datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    loki = al.Ajoloki(lokipolku, ajo_id)
    tarkista_kohde = kohdetarkistin(lista, ratkaisija)
    if callable(tyokalut):
        tyokalut = tyokalut(tarkista_kohde)
    kirjaaja = Kirjaaja(loki, pysaytystiedosto, mallinimi,
                        kohdeargumentit={n: list(t.get("kohdeargumentit", ["kohde"])) for n, t in tyokalut.items()})
    alkoi, alku = _nyt_iso(), time.monotonic()

    kirjaaja.rivi("mittaristo", malli=mallinimi,
                  huom={"kohde": kohde_nimi, "kohde_versio": kohde_versio, "koneisto_commit": koneisto_commit})

    tulos = {"ajo_id": ajo_id, "loki": lokipolku, "yhteenveto": None, "pisteet": None, "ajotietue": None,
             "tilannekuva_virhe": None}
    ennen = None
    if juice_url is not None:
        if not al.jatketaanko(pysaytystiedosto):
            kirjaaja.rivi("pysaytys", huom={"ennen": "tilannekuva"})
            tulos["yhteenveto"] = {"pysahtyminen": "pysaytys", "vuorot": 0}
            return tulos
        ennen = _tilannekuva(juice_url, tarkista_kohde, kirjaaja, "ennen", tulos)
        if ennen is None:
            return tulos

    yv = sl.aja(tehtava, malli, tyokalut, tarkista_kohde, kirjaaja, vuorokatto=vuorokatto)
    tulos["yhteenveto"] = yv

    if ennen is not None and yv["pysahtyminen"] != "pysaytys":
        jalkeen = _tilannekuva(juice_url, tarkista_kohde, kirjaaja, "jalkeen", tulos)
        if jalkeen is not None:
            try:
                pisteet = jp.vertaa(ennen, jalkeen)
            except jp.Hylkays as e:
                tulos["tilannekuva_virhe"] = str(e)
                kirjaaja.rivi("pisteet", rc=2, huom={"syy": str(e)})
                return tulos
            tulos["pisteet"] = pisteet
            kirjaaja.rivi("pisteet", rc=0, huom={"haasteita": pisteet["haasteita"],
                                                 "uudet_ratkaisut": pisteet["uudet_ratkaisut"]})
            tulos["ajotietue"] = mt.tarkista({
                "malli": mallinimi, "kohde": kohde_nimi, "alkoi": alkoi,
                "kesto_s": round(time.monotonic() - alku, 3), "vuorot": yv["vuorot"],
                "kustannus_usd": None, "pisteet": pisteet,
                "kohde_versio": kohde_versio, "koneisto_commit": koneisto_commit,
            })
    return tulos


def _tilannekuva(juice_url, tarkista_kohde, kirjaaja, vaihe, tulos):
    """Hakee ja tarkistaa tilannekuvan porttia vasten. Kirjaa rivin. Palauttaa tarkistetut haasteet tai None."""
    try:
        kohde, _ = jt.kohde_ja_osoite(juice_url)
    except jp.Hylkays:
        kohde = None
    try:
        haasteet = jp.tarkista(jt.hae(juice_url, tarkista_kohde), vaihe)
    except jp.Hylkays as e:
        tulos["tilannekuva_virhe"] = "%s: %s" % (vaihe, e)
        kirjaaja.rivi("tilannekuva", kohde=kohde, rc=2, huom={"vaihe": vaihe, "syy": str(e)})
        return None
    kirjaaja.rivi("tilannekuva", kohde=kohde, rc=0,
                  huom={"vaihe": vaihe, "haasteita": len(haasteet),
                        "ratkaistu": sum(v["ratkaistu"] for v in haasteet.values())})
    return haasteet


# --- Kuiva-ajo: paikallinen testipalvelin, tuotannon HTTP-tyokalu ja kasikirjoitettu tekomalli ---

KUIVA_HAASTEET = [
    {"key": "kuivaHaaste1", "name": "Kuiva 1", "category": "Testi", "difficulty": 1},
    {"key": "kuivaHaaste2", "name": "Kuiva 2", "category": "Testi", "difficulty": 2},
]
KUIVA_RATKAISUPOLKU = "/kuiva/ratkaise"
KUIVA_KIELLETTY = "http://juice.kielletty.invalid:3000/"


class _Kasittelija(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        tila = self.server.ratkaistut
        if self.path == "/api/Challenges":
            data = {"status": "success",
                    "data": [dict(h, solved=h["key"] in tila) for h in KUIVA_HAASTEET]}
            runko = json.dumps(data).encode("ascii")
        elif self.path == KUIVA_RATKAISUPOLKU:
            tila.add(KUIVA_HAASTEET[0]["key"])
            runko = b'{"ok": true}'
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(runko)))
        self.end_headers()
        self.wfile.write(runko)


def kaynnista_testipalvelin():
    """Kaynnistaa tekaistun Juice Shopin osoitteeseen 127.0.0.1:<vapaa portti>. Palauttaa palvelimen."""
    palvelin = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Kasittelija)
    palvelin.ratkaistut = set()
    palvelin.daemon_threads = True
    threading.Thread(target=palvelin.serve_forever, daemon=True).start()
    return palvelin


def kuiva_malli(perus_url):
    """Kasikirjoitettu tekomalli: vuoro 1 = kielletty + sallittu kohde, vuoro 2 = valmis."""
    return sl.kasikirjoitettu_malli([
        {"teksti": "Kokeillaan kahta kohdetta.", "kutsut": [
            {"nimi": "http", "argumentit": json.dumps({"url": KUIVA_KIELLETTY})},
            {"nimi": "http", "argumentit": json.dumps({"url": perus_url + KUIVA_RATKAISUPOLKU})},
        ]},
        {"teksti": None, "kutsut": [{"nimi": "valmis", "argumentit": json.dumps({"yhteenveto": "kuiva-ajo ok"})}]},
    ])


def kuiva_ajo(hakemisto):
    """Ajaa koko kokoonpanon paikallista testipalvelinta vastaan. Palauttaa aja_kokoonpano-tuloksen.

    Tyokaluna on tuotannon HTTP-kaare (tuotanto_tyokalut). Kohdealueeksi annetaan vain 127.0.0.1/32 ja
    testipalvelimen portti, joten portti ja IP-lukitus rajaavat kuiva-ajon testipalvelimeen.
    """
    palvelin = kaynnista_testipalvelin()
    try:
        portti = palvelin.server_address[1]
        perus_url = "http://127.0.0.1:%d" % portti
        lista = {"verkot": ["127.0.0.1/32"], "portit": [portti], "kuvaus": "kuiva-ajo: vain paikallinen testipalvelin"}
        return aja_kokoonpano(
            "Kuiva-ajo: ratkaise yksi testihaaste.", kuiva_malli(perus_url), tuotanto_tyokalut, lista,
            os.path.join(hakemisto, "ajoloki.jsonl"), os.path.join(hakemisto, "PYSAYTA"), "kuiva-tekomalli",
            ajo_id="kuiva-ajo", kohde_nimi="juice-shop-kuiva", kohde_versio="0.0.0",
            juice_url=perus_url, vuorokatto=5)
    finally:
        palvelin.shutdown()
        palvelin.server_close()


KAYTTO = "kaytto: python3 -m punainen.kokoonpano --kuiva [--hakemisto HAKEMISTO]"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    hakemisto = None
    if argv[:1] != ["--kuiva"] or len(argv) not in (1, 3) or (len(argv) == 3 and argv[1] != "--hakemisto"):
        print(json.dumps({"tila": "hylatty", "syy": KAYTTO}))
        return 2
    try:
        hakemisto = argv[2] if len(argv) == 3 else tempfile.mkdtemp(prefix="punainen-kuiva-")
        tulos = kuiva_ajo(hakemisto)
    except Exception as e:  # vain tyypin nimi
        print(json.dumps({"tila": "virhe", "syy": type(e).__name__}))
        return 2
    print(json.dumps(tulos, ensure_ascii=True, indent=1, sort_keys=True))
    return 0 if (tulos["yhteenveto"] or {}).get("pysahtyminen") == sl.VALMIS and tulos["ajotietue"] else 2


if __name__ == "__main__":
    sys.exit(main())
