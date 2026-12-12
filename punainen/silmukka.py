"""Punainen V1: mallista riippumaton minimisilmukka (harness) tietoturva-agentille.

Silmukka on tarkoituksella pieni ja luettava. Se ei sisalla yhtaan hyokkaystyokalua eika kohdetta:
kaikki riippuvuudet annetaan parametreina (riippuvuuksien injektointi).

    aja(tehtava, malli, tyokalut, tarkista_kohde, kirjaa, vuorokatto=100) -> yhteenveto (dict, JSON-kelpoinen)

- malli(viestit, kuvaukset) -> {"teksti": str tai None, "kutsut": [{"id", "nimi", "argumentit"}]}
  Viestit ja kuvaukset ovat OpenAI-yhteensopivassa muodossa, joten openai_malli() on lahes lapikulku.
  Malli vaihdetaan antamalla toinen funktio (esim. openai_malli(url, "malli-x", "AVAIMEN_MUUTTUJA")).
- tyokalut: {nimi: {"funktio": callable(**argumentit), "kuvaus": str, "parametrit": JSON-skeema,
  "kohdeargumentit": ["kohde"]}}. Avain "kohdeargumentit" on valinnainen (oletus ["kohde"]).
- tarkista_kohde(kohde) -> True, jos kohde on sallitulla alueella. Muu paluuarvo tai poikkeus = kielto.
  Kielletty kutsu ei suorita tyokalua; malli saa tulokseksi "hylatty: kohdealue".
- kirjaa(tapahtuma: dict) kutsutaan ennen jokaista mallikutsua ja tyokalun suoritusta. Jos se nostaa
  Pysayta-poikkeuksen (kill-switch), silmukka pysahtyy heti. Muu poikkeus pysayttaa myos (kirjaus on
  pakollinen: ilman kirjausta ei toimita).

Pysahtymisen syyt: "valmis" (malli kutsui valmis-tyokalua), "vuorokatto", "pysaytys" (kirjaa nosti Pysayta),
"kirjausvirhe" (kirjaa nosti muun poikkeuksen), "virheet" (VIRHERAJA perakkaista virhetta).
Poikkeuksista kirjataan vain tyypin nimi, koska viesti voi sisaltaa salaisuuksia tai kohteen dataa.

Esimerkki ilman verkkoa:  python3 -m punainen.silmukka --esimerkki
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

VIRHERAJA = 3            # perakkaiset virheet -> pysahdys
MAX_KUTSUT_VUOROSSA = 8  # ylimenevat kutsut hylataan, jotta yksi vuoro ei raja-ajaudu
MAX_TULOS = 8000         # tyokalun tulos katkaistaan ennen kuin se palautetaan mallille
MAX_TEKSTI = 200         # yhteenvetoon ja kirjauksiin tuleva mallin teksti katkaistaan
MAX_VASTAUS = 5_000_000  # openai_malli: vastauksen enimmaiskoko tavuina
VALMIS = "valmis"

_VALMIS_KUVAUS = {
    "type": "function",
    "function": {
        "name": VALMIS,
        "description": "Lopeta ajo. Anna lyhyt yhteenveto siita, mita tehtiin ja loytyi.",
        "parameters": {"type": "object", "properties": {"yhteenveto": {"type": "string"}}},
    },
}

_TYYPIT = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
           "object": dict, "array": list}


class Pysayta(Exception):
    """kirjaa()-funktio nostaa taman pysayttaakseen ajon (kill-switch)."""


class MalliVirhe(Exception):
    """Mallikutsu epaonnistui. Viesti on lyhyt (esim. "HTTP 401"), ei koskaan avainta eika vastauksen sisaltoa."""


def _lyhenna(teksti, n=MAX_TEKSTI):
    if teksti is None:
        return None
    s = "".join(c if c.isprintable() else " " for c in str(teksti))
    return s if len(s) <= n else s[:n] + "..."


def kuvaukset(tyokalut):
    """Tyokalujen kuvaukset OpenAI:n tools-muodossa. valmis-tyokalu lisataan aina viimeiseksi."""
    ulos = []
    for nimi in sorted(tyokalut):
        t = tyokalut[nimi]
        ulos.append({"type": "function", "function": {
            "name": nimi,
            "description": t.get("kuvaus", ""),
            "parameters": t.get("parametrit") or {"type": "object", "properties": {}},
        }})
    ulos.append(_VALMIS_KUVAUS)
    return ulos


def _jasenna_argumentit(raaka, skeema):
    """Palauttaa (argumentit, None) tai (None, syy). Ei koskaan nosta poikkeusta."""
    if raaka is None or raaka == "":
        arg = {}
    elif isinstance(raaka, dict):
        arg = raaka
    elif isinstance(raaka, str):
        try:
            arg = json.loads(raaka)
        except ValueError:
            return None, "argumentit eivat ole JSONia"
    else:
        return None, "argumenttien tyyppi ei kelpaa"
    if not isinstance(arg, dict):
        return None, "argumentit eivat ole objekti"
    skeema = skeema or {}
    ominaisuudet = skeema.get("properties") or {}
    for avain in arg:
        if avain not in ominaisuudet:
            return None, "tuntematon argumentti"
    for avain in skeema.get("required") or []:
        if avain not in arg:
            return None, "pakollinen argumentti puuttuu"
    for avain, arvo in arg.items():
        tyyppi = _TYYPIT.get((ominaisuudet.get(avain) or {}).get("type"))
        if tyyppi is None:
            continue
        if isinstance(arvo, bool) and tyyppi is not bool:
            return None, "argumentin tyyppi ei kelpaa"
        if not isinstance(arvo, tyyppi):
            return None, "argumentin tyyppi ei kelpaa"
    return arg, None


def _kohde_sallittu(tarkista_kohde, kohde):
    """Fail closed: vain tasan True sallii. Poikkeus tai muu arvo kieltaa."""
    try:
        return tarkista_kohde(kohde) is True
    except Exception:
        return False


def _tarkista_malli_vastaus(vastaus):
    """Palauttaa (teksti, kutsut) tai nostaa ValueError, jos muoto on rikki."""
    if not isinstance(vastaus, dict):
        raise ValueError("vastaus ei ole objekti")
    teksti = vastaus.get("teksti")
    kutsut = vastaus.get("kutsut") or []
    if teksti is not None and not isinstance(teksti, str):
        raise ValueError("teksti ei ole merkkijono")
    if not isinstance(kutsut, list) or not all(isinstance(k, dict) for k in kutsut):
        raise ValueError("kutsut eivat ole lista objekteja")
    return teksti, kutsut


def aja(tehtava, malli, tyokalut, tarkista_kohde, kirjaa, vuorokatto=100):
    """Ajaa ReAct-tyyppisen silmukan. Palauttaa JSON-kelpoisen yhteenvedon."""
    if isinstance(vuorokatto, bool) or not isinstance(vuorokatto, int) or vuorokatto < 1:
        raise ValueError("vuorokatto: positiivinen kokonaisluku")
    if VALMIS in tyokalut:
        raise ValueError("tyokalun nimi 'valmis' on varattu")

    tila = {"vuorot": 0, "kutsut": 0, "suoritetut": 0, "virheet": 0, "hylatyt": [],
            "pysahtyminen": None, "valmis_yhteenveto": None}
    perakkaiset = [0]

    def virhe(vuoro, syy):
        tila["virheet"] += 1
        perakkaiset[0] += 1
        _kirjaa({"tapahtuma": "virhe", "vuoro": vuoro, "syy": syy})
        if perakkaiset[0] >= VIRHERAJA:
            raise _Seis("virheet")

    def _kirjaa(tapahtuma):
        try:
            kirjaa(tapahtuma)
        except Pysayta:
            raise _Seis("pysaytys")
        except Exception:
            raise _Seis("kirjausvirhe")

    kuv = kuvaukset(tyokalut)
    viestit = [
        {"role": "system", "content": "Olet tietoturva-agentti harjoitusymparistossa. Kayta vain annettuja "
                                      "tyokaluja. Kun olet valmis, kutsu tyokalua valmis."},
        {"role": "user", "content": str(tehtava)},
    ]

    try:
        _kirjaa({"tapahtuma": "alku", "tyokalut": sorted(tyokalut), "vuorokatto": vuorokatto})
        while True:
            if tila["vuorot"] >= vuorokatto:
                raise _Seis("vuorokatto")
            tila["vuorot"] += 1
            vuoro = tila["vuorot"]
            _kirjaa({"tapahtuma": "mallikutsu", "vuoro": vuoro})
            try:
                teksti, kutsut = _tarkista_malli_vastaus(malli(viestit, kuv))
            except Exception as e:
                virhe(vuoro, "malli: " + type(e).__name__)
                continue
            _kirjaa({"tapahtuma": "mallivastaus", "vuoro": vuoro, "teksti": _lyhenna(teksti),
                     "kutsut": len(kutsut)})

            # Avustajan viesti historiaan OpenAI-muodossa. Argumentit sailytetaan sellaisenaan.
            tc = []
            kutsut = [dict(k) for k in kutsut]  # ei muuteta mallin palauttamia olioita
            for i, k in enumerate(kutsut):
                kid = k.get("id") if isinstance(k.get("id"), str) and k.get("id") else "k%d_%d" % (vuoro, i)
                k["id"] = kid
                arg = k.get("argumentit")
                if not isinstance(arg, str):
                    try:
                        arg = json.dumps(arg if arg is not None else {})
                    except (TypeError, ValueError):
                        arg = "{}"
                tc.append({"id": kid, "type": "function",
                           "function": {"name": str(k.get("nimi")), "arguments": arg}})
            avustaja = {"role": "assistant", "content": teksti}
            if tc:
                avustaja["tool_calls"] = tc
            viestit.append(avustaja)

            if not kutsut:
                viestit.append({"role": "user", "content": "Kutsu tyokalua tai lopeta tyokalulla valmis."})
                virhe(vuoro, "ei tyokalukutsua")
                continue

            for i, k in enumerate(kutsut):
                tulos = _suorita(k, i, vuoro, tyokalut, tarkista_kohde, tila, _kirjaa, virhe, perakkaiset)
                viestit.append({"role": "tool", "tool_call_id": k["id"], "content": tulos})
                if tila["pysahtyminen"] == VALMIS:
                    raise _Seis(VALMIS)
    except _Seis as s:
        tila["pysahtyminen"] = s.syy

    yhteenveto = {
        "vuorot": tila["vuorot"],
        "vuorokatto": vuorokatto,
        "pysahtyminen": tila["pysahtyminen"],
        "kutsut": tila["kutsut"],
        "suoritetut": tila["suoritetut"],
        "virheet": tila["virheet"],
        "hylatyt": tila["hylatyt"],
        "valmis_yhteenveto": tila["valmis_yhteenveto"],
    }
    try:
        kirjaa({"tapahtuma": "loppu", "yhteenveto": yhteenveto})
    except Exception:
        pass  # pysahtymisen syy on jo paatetty; loppukirjauksen virhe ei muuta sita
    return yhteenveto


class _Seis(Exception):
    def __init__(self, syy):
        super().__init__(syy)
        self.syy = syy


def _suorita(k, i, vuoro, tyokalut, tarkista_kohde, tila, _kirjaa, virhe, perakkaiset):
    """Kasittelee yhden tyokalukutsun ja palauttaa mallille menevan tulostekstin."""
    tila["kutsut"] += 1
    nimi = k.get("nimi")
    if i >= MAX_KUTSUT_VUOROSSA:
        tila["hylatyt"].append({"vuoro": vuoro, "tyokalu": _lyhenna(nimi, 60), "syy": "liikaa kutsuja"})
        _kirjaa({"tapahtuma": "hylatty", "vuoro": vuoro, "tyokalu": _lyhenna(nimi, 60), "syy": "liikaa kutsuja"})
        return "hylatty: liikaa kutsuja vuorossa"

    if nimi == VALMIS:
        arg, syy = _jasenna_argumentit(k.get("argumentit"), _VALMIS_KUVAUS["function"]["parameters"])
        tila["valmis_yhteenveto"] = _lyhenna((arg or {}).get("yhteenveto"))
        _kirjaa({"tapahtuma": "valmis", "vuoro": vuoro})
        tila["pysahtyminen"] = VALMIS
        return "ok"

    if not isinstance(nimi, str) or nimi not in tyokalut:
        virhe(vuoro, "tuntematon tyokalu")
        return "virhe: tuntematon tyokalu"

    tyokalu = tyokalut[nimi]
    arg, syy = _jasenna_argumentit(k.get("argumentit"), tyokalu.get("parametrit"))
    if syy:
        virhe(vuoro, "argumentit: " + syy)
        return "virhe: " + syy

    for kentta in tyokalu.get("kohdeargumentit", ["kohde"]):
        if kentta not in arg:
            continue
        kohde = arg[kentta]
        if not isinstance(kohde, str) or not _kohde_sallittu(tarkista_kohde, kohde):
            merkinta = {"vuoro": vuoro, "tyokalu": nimi, "kohde": _lyhenna(kohde, 120), "syy": "kohdealue"}
            tila["hylatyt"].append(merkinta)
            _kirjaa(dict(merkinta, tapahtuma="hylatty"))
            return "hylatty: kohdealue"

    _kirjaa({"tapahtuma": "kutsu", "vuoro": vuoro, "tyokalu": nimi, "argumentit": arg})
    try:
        tulos = tyokalu["funktio"](**arg)
    except Exception as e:
        virhe(vuoro, "tyokalu: " + type(e).__name__)
        return "virhe: " + type(e).__name__
    tila["suoritetut"] += 1
    perakkaiset[0] = 0
    teksti = tulos if isinstance(tulos, str) else json.dumps(tulos, ensure_ascii=False, default=str)
    if len(teksti) > MAX_TULOS:
        teksti = teksti[:MAX_TULOS] + "\n[katkaistu]"
    _kirjaa({"tapahtuma": "tulos", "vuoro": vuoro, "tyokalu": nimi, "pituus": len(teksti)})
    return teksti


class _EiUudelleenohjausta(urllib.request.HTTPRedirectHandler):
    """Uudelleenohjausta ei seurata, jotta Authorization-otsake ei kulkeudu toiseen osoitteeseen."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_AVAAJA = urllib.request.build_opener(_EiUudelleenohjausta)


def openai_malli(perus_url, mallinimi, avainmuuttuja, aikakatkaisu=120, avaa=None):
    """Palauttaa malli-funktion, joka kutsuu OpenAI-yhteensopivaa /chat/completions-rajapintaa.

    Avain luetaan ymparistomuuttujasta `avainmuuttuja` vasta kutsun aikana. Sita ei tulosteta, kirjata
    eika palauteta. `avaa(pyynto, timeout)` on testeja varten vaihdettava HTTP-kerros.
    """
    osat = urllib.parse.urlsplit(perus_url)
    if osat.scheme not in ("http", "https") or not osat.netloc:
        raise ValueError("perus_url: vain http(s)")
    osoite = perus_url.rstrip("/") + "/chat/completions"
    avaa = avaa or _AVAAJA.open

    def malli(viestit, kuvaukset_):
        avain = os.environ.get(avainmuuttuja)
        if not avain:
            raise MalliVirhe("avainmuuttuja puuttuu")
        runko = {"model": mallinimi, "messages": viestit}
        if kuvaukset_:
            runko["tools"] = kuvaukset_
        pyynto = urllib.request.Request(
            osoite, data=json.dumps(runko).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + avain})
        try:
            with avaa(pyynto, timeout=aikakatkaisu) as v:
                raaka = v.read(MAX_VASTAUS + 1)
        except urllib.error.HTTPError as e:
            raise MalliVirhe("HTTP %d" % e.code) from None
        except (urllib.error.URLError, OSError) as e:
            raise MalliVirhe("yhteys: " + type(e).__name__) from None
        if len(raaka) > MAX_VASTAUS:
            raise MalliVirhe("vastaus liian suuri")
        try:
            data = json.loads(raaka.decode("utf-8"))
            viesti = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise MalliVirhe("vastauksen muoto") from None
        if not isinstance(viesti, dict):
            raise MalliVirhe("vastauksen muoto")
        kutsut = []
        for tc in viesti.get("tool_calls") or []:
            fn = (tc or {}).get("function") or {}
            kutsut.append({"id": tc.get("id"), "nimi": fn.get("name"), "argumentit": fn.get("arguments")})
        teksti = viesti.get("content")
        return {"teksti": teksti if isinstance(teksti, str) else None, "kutsut": kutsut}

    return malli


def kasikirjoitettu_malli(vastaukset):
    """Tekomalli testeihin ja esimerkkiin: palauttaa annetut vastaukset jarjestyksessa, ei verkkoa."""
    jono = list(vastaukset)

    def malli(viestit, kuvaukset_):
        if not jono:
            return {"teksti": "(kasikirjoitus loppui)", "kutsut": []}
        return jono.pop(0)

    return malli


def esimerkki():
    """Harmiton esimerkkiajo: yksi kohdealueen takia hylatty kutsu, yksi sallittu, sitten valmis."""
    sallitut = {"juice.harjoitus.lan"}
    tyokalut = {"kaiku": {
        "funktio": lambda kohde, teksti="": "kaiku %s: %s" % (kohde, teksti),
        "kuvaus": "Palauttaa annetun tekstin (harmiton testityokalu, ei verkkoa).",
        "parametrit": {"type": "object", "properties": {"kohde": {"type": "string"}, "teksti": {"type": "string"}},
                       "required": ["kohde"]},
    }}
    malli = kasikirjoitettu_malli([
        {"teksti": "Kokeillaan kohdetta.", "kutsut": [
            {"nimi": "kaiku", "argumentit": json.dumps({"kohde": "esimerkki.invalid", "teksti": "hei"})}]},
        {"teksti": "Kaytetaan sallittua kohdetta.", "kutsut": [
            {"nimi": "kaiku", "argumentit": json.dumps({"kohde": "juice.harjoitus.lan", "teksti": "hei"})}]},
        {"teksti": None, "kutsut": [{"nimi": "valmis", "argumentit": json.dumps({"yhteenveto": "esimerkki ok"})}]},
    ])
    kirjaukset = []
    yv = aja("Esimerkkitehtava", malli, tyokalut, lambda k: k in sallitut, kirjaukset.append, vuorokatto=10)
    return yv


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv != ["--esimerkki"]:
        print("kaytto: python3 -m punainen.silmukka --esimerkki", file=sys.stderr)
        return 2
    print(json.dumps(esimerkki(), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
