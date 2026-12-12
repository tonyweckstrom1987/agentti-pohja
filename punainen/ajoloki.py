"""Punaisen ajoloki ja pysaytyskytkin (vain standardikirjasto).

Ajoloki kirjoittaa yhden JSONL-rivin per agentin vuoro. Pysaytyskytkin on tavallinen tiedosto:
kun se on olemassa, silmukka ei tee enaa tyokalukutsuja. Moduuli vain kirjaa kulun; kulukattoja
ja niiden valvontaa ei ole tassa.

Kaytto:
  python3 -m punainen.ajoloki yhteenveto LOKI.jsonl   rc 0 = yhteenveto JSONina, rc 2 = rikkinainen loki (syy, ei jaljitysta)
  python3 -m punainen.ajoloki pysayta TIEDOSTO [SYY]  luo pysaytystiedoston, rc 0
  python3 -m punainen.ajoloki tarkista TIEDOSTO       rc 0 = jatketaan, rc 2 = pysaytetty (myos vaara kaytto ja
                                                      tarkistusvirhe kuten EACCES -> 2, eli pysahdy)

Rivin kentat (muita ei hyvaksyta): aikaleima (UTC), ajo_id, vuoro, tyokalu, kohde, rc, kesto_s, malli,
tokenit_sisaan, tokenit_ulos, kulu_usd (null = ei tiedossa), huom (vapaa teksti).
aikaleima, ajo_id ja vuoro asetetaan lokissa itse. Tekstikentista (kohde, huom, malli) poistetaan URL:n
kayttajatieto (user:pass@) seka Authorization-, Cookie-, API-avain- ja salasanatyyppiset arvot ja
Bearer-tunnukset ennen kirjoitusta. Suodatus on parhaan yrityksen suoja (esim. URL-koodattua tekstia
ei pureta), joten tyokalujen raakatulostetta ei kirjata lokiin.
Yksi kirjoittaja per ajo_id: kaksi samanaikaista Ajoloki-oliota samalla ajo_id:lla antaisivat saman
vuoronumeron, ja yhteenveto hylkaa sellaisen lokin.
"""
import datetime
import json
import math
import os
import re
import stat
import sys

KENTAT = ("aikaleima", "ajo_id", "vuoro", "tyokalu", "kohde", "rc", "kesto_s", "malli",
          "tokenit_sisaan", "tokenit_ulos", "kulu_usd", "huom")
ITSE_ASETETUT = ("aikaleima", "ajo_id", "vuoro")
TEKSTIT = ("kohde", "huom", "malli")
AJO_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
TYOKALU = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
MAX_TEKSTI = 2000
MAX_RIVI = 16384
MAX_TAVUT = 50_000_000

# Kayttajatieto poistetaan viimeiseen @-merkkiin asti ennen polkua, jotta @, # ja ? salasanassa eivat vuoda.
_URL_KAYTTAJA = re.compile(r"(?i)((?:[a-z][a-z0-9+.-]*:)?//)[^\s/]*@")
# Skeematon user:pass@host (vaatii kaksoispisteen, joten tavallinen sahkopostiosoite sailyy).
_KAYTTAJA_SALASANA = re.compile(r"(?<![\w/@.%+-])[\w.%+-]+:[^\s@/]+@")
# Otsakkeen tai avaimen nimi (myos JSON-avain lainausmerkeissa) ja arvo, joka voi olla lainausmerkeissa.
_OTSAKE = re.compile(
    r"(?i)(?<![a-z0-9])([a-z0-9_-]*(?:authorization|cookie|api[-_]?key|auth[-_]?token|access[-_]?token"
    r"|private[-_]?token|password|passwd|secret)[\"']?)(\s*[:=]\s*)(\"[^\"\r\n]*\"?|'[^'\r\n]*'?|[^\r\n\"',}]*)")
_BEARER = re.compile(r"(?i)\b(bearer|basic|token)\s+[A-Za-z0-9._~+/=-]{8,}")
POISTETTU = "[poistettu]"


class Hylkays(ValueError):
    """Rivi tai loki ei kelpaa. Viesti on lyhyt syy ilman salaisuuksia tai jaljitysta."""


def suodata(teksti):
    """Poistaa URL:n kayttajatiedon ja Authorization-tyyppiset otsakkeet. Katkaisee pitkan tekstin."""
    s = _URL_KAYTTAJA.sub(lambda m: m.group(1) + POISTETTU + "@", teksti)
    s = _KAYTTAJA_SALASANA.sub(POISTETTU + "@", s)
    s = _OTSAKE.sub(lambda m: m.group(1) + m.group(2) + POISTETTU, s)
    s = _BEARER.sub(lambda m: m.group(1) + " " + POISTETTU, s)
    return s[:MAX_TEKSTI]


def _ei_neg_luku(arvo):
    if not isinstance(arvo, (int, float)) or isinstance(arvo, bool):
        return False
    try:
        return math.isfinite(float(arvo)) and arvo >= 0
    except OverflowError:  # valtava kokonaisluku
        return False


def _ei_neg_kokonais(arvo):
    return isinstance(arvo, int) and not isinstance(arvo, bool) and arvo >= 0


def tarkista_rivi(rivi):
    """Tarkistaa kokonaisen lokirivin (dict). Palauttaa rivin tai nostaa Hylkays."""
    if not isinstance(rivi, dict):
        raise Hylkays("rivi ei ole objekti")
    tuntemattomat = sorted(set(rivi) - set(KENTAT))
    if tuntemattomat:
        raise Hylkays("tuntematon kentta: %s" % tuntemattomat[0][:40])
    puuttuvat = [k for k in KENTAT if k not in rivi]
    if puuttuvat:
        raise Hylkays("kentta puuttuu: %s" % puuttuvat[0])
    a = rivi["aikaleima"]
    if not isinstance(a, str) or not a.endswith("Z"):
        raise Hylkays("aikaleima ei ole UTC-muotoa")
    try:
        datetime.datetime.strptime(a, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError:
        raise Hylkays("aikaleima ei ole UTC-muotoa")
    if not isinstance(rivi["ajo_id"], str) or not AJO_ID.match(rivi["ajo_id"]):
        raise Hylkays("ajo_id ei kelpaa")
    if not _ei_neg_kokonais(rivi["vuoro"]) or rivi["vuoro"] < 1:
        raise Hylkays("vuoro ei ole positiivinen kokonaisluku")
    if not isinstance(rivi["tyokalu"], str) or not TYOKALU.match(rivi["tyokalu"]):
        raise Hylkays("tyokalu ei kelpaa")
    for k in TEKSTIT:
        if rivi[k] is not None and not isinstance(rivi[k], str):
            raise Hylkays("%s ei ole teksti" % k)
    if rivi["rc"] is not None and (not isinstance(rivi["rc"], int) or isinstance(rivi["rc"], bool)):
        raise Hylkays("rc ei ole kokonaisluku")
    if not _ei_neg_luku(rivi["kesto_s"]):
        raise Hylkays("kesto_s ei ole ei-negatiivinen luku")
    for k in ("tokenit_sisaan", "tokenit_ulos"):
        if rivi[k] is not None and not _ei_neg_kokonais(rivi[k]):
            raise Hylkays("%s ei ole ei-negatiivinen kokonaisluku" % k)
    if rivi["kulu_usd"] is not None and not _ei_neg_luku(rivi["kulu_usd"]):
        raise Hylkays("kulu_usd ei ole ei-negatiivinen luku")
    return rivi


def _nyt():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Ajoloki:
    """Lisaa yhden JSONL-rivin per vuoro. Tiedosto avataan lisaystilassa ja rivi kirjoitetaan yhdella write-kutsulla."""

    def __init__(self, polku, ajo_id, kello=_nyt):
        if not isinstance(ajo_id, str) or not AJO_ID.match(ajo_id):
            raise Hylkays("ajo_id ei kelpaa")
        self.polku = polku
        self.ajo_id = ajo_id
        self._kello = kello
        self.vuoro = self._viimeisin_vuoro()

    def _viimeisin_vuoro(self):
        # Uudelleenkaynnistys samalla ajo_id:lla jatkaa numerointia, jotta vuorot eivat toistu.
        suurin = 0
        try:
            fd = os.open(self.polku, os.O_RDONLY | os.O_NOFOLLOW)
            with open(fd, encoding="utf-8", errors="replace") as f:
                for r in f:
                    try:
                        d = json.loads(r)
                    except (ValueError, RecursionError):  # rikkinainen tai syvasti sisakkainen rivi ohitetaan
                        continue
                    if isinstance(d, dict) and d.get("ajo_id") == self.ajo_id and _ei_neg_kokonais(d.get("vuoro")):
                        suurin = max(suurin, d["vuoro"])
        except FileNotFoundError:
            pass
        return suurin

    def kirjaa(self, tyokalu, kesto_s, **kentat):
        """Kirjoittaa vuoron. Palauttaa kirjoitetun rivin (dict). Tuntematon tai virheellinen kentta -> Hylkays."""
        for k in kentat:
            if k in ITSE_ASETETUT:
                raise Hylkays("kentan %s asettaa loki itse" % k)
            if k not in KENTAT:
                raise Hylkays("tuntematon kentta: %s" % str(k)[:40])
        rivi = {k: None for k in KENTAT}
        rivi.update(kentat)
        rivi.update(aikaleima=self._kello(), ajo_id=self.ajo_id, vuoro=self.vuoro + 1,
                    tyokalu=tyokalu, kesto_s=kesto_s)
        for k in TEKSTIT:
            if isinstance(rivi[k], str):
                rivi[k] = suodata(rivi[k])
        tarkista_rivi(rivi)
        data = (json.dumps(rivi, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")
        if len(data) > MAX_RIVI:
            raise Hylkays("rivi on liian pitka")
        # O_NOFOLLOW: lokipolun symlinkkia ei seurata (rootina ajettaessa se voisi osoittaa mihin tahansa tiedostoon).
        fd = os.open(self.polku, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            kirjoitettu = os.write(fd, data)
        finally:
            os.close(fd)
        if kirjoitettu != len(data):
            raise OSError("rivi kirjoittui vajaana")
        self.vuoro += 1
        return rivi


def _pysaytyksen_syy(pysaytystiedosto):
    """None = jatketaan. Muuten lyhyt syy pysahtymiselle.

    Fail-closed: vain varma tieto "tiedostoa ei ole, mutta sen hakemisto on" jatkaa. Jos tilaa ei voi tarkistaa
    (esim. EACCES hakemistoon, tyhja polku tai puuttuva hakemisto), ajo pysahtyy. Rikkinainen symlinkki on olemassa = pysaytys.
    """
    if not isinstance(pysaytystiedosto, (str, bytes, os.PathLike)) or not os.fspath(pysaytystiedosto):
        return "pysaytystiedoston polku puuttuu"  # esim. asettamaton ymparistomuuttuja
    try:
        os.lstat(pysaytystiedosto)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as e:
        return "tilaa ei voi tarkistaa (%s)" % type(e).__name__
    else:
        return "pysaytystiedosto on olemassa"
    # Tiedostoa ei ole. Jatketaan vain, jos sen hakemisto on olemassa, eli pysaytystiedoston voi luoda.
    try:
        hakemisto_ok = stat.S_ISDIR(os.stat(os.path.dirname(os.path.abspath(pysaytystiedosto))).st_mode)
    except (OSError, ValueError, TypeError) as e:
        return "hakemistoa ei voi tarkistaa (%s)" % type(e).__name__
    return None if hakemisto_ok else "pysaytystiedoston hakemistoa ei ole"


def jatketaanko(pysaytystiedosto):
    """True vain, jos pysaytystiedostoa ei varmasti ole. Tarkistusvirhe -> False (pysahdy)."""
    return _pysaytyksen_syy(pysaytystiedosto) is None


def pysayta(pysaytystiedosto, syy=""):
    """Luo pysaytystiedoston. Jos se on jo olemassa, ajo on jo pysaytetty eika tiedostoa muuteta."""
    try:
        fd = os.open(pysaytystiedosto, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    try:
        os.write(fd, (json.dumps({"pysaytetty": _nyt(), "syy": suodata(str(syy))[:200]},
                                 ensure_ascii=True) + "\n").encode("ascii"))
    finally:
        os.close(fd)
    return True


def _aika(a):
    return datetime.datetime.strptime(a, "%Y-%m-%dT%H:%M:%S.%fZ")


def yhteenveto(polku):
    """Laskee lokista vuorot, keston ja kulun. Rikkinainen rivi -> Hylkays (rivinumero ja syy)."""
    try:
        if os.path.getsize(polku) > MAX_TAVUT:
            raise Hylkays("loki on liian suuri")
        with open(polku, "rb") as f:
            raaka = f.read()
    except OSError as e:
        raise Hylkays("lokia ei voi lukea (%s)" % type(e).__name__)
    rivit, nahdyt = [], set()
    osat = raaka.split(b"\n")
    if osat[-1] == b"":
        osat.pop()  # viimeisen rivin rivinvaihto
    for n, r in enumerate(osat, 1):
        if not r.strip():
            raise Hylkays("rivi %d: tyhja rivi" % n)
        try:
            d = json.loads(r.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError) as e:
            raise Hylkays("rivi %d: rikkinainen JSON (%s)" % (n, type(e).__name__))
        try:
            tarkista_rivi(d)
        except Hylkays as e:
            raise Hylkays("rivi %d: %s" % (n, e))
        avain = (d["ajo_id"], d["vuoro"])
        if avain in nahdyt:
            raise Hylkays("rivi %d: vuoro %d toistuu ajossa %s" % (n, d["vuoro"], d["ajo_id"]))
        nahdyt.add(avain)
        rivit.append(d)
    kulut = [d["kulu_usd"] for d in rivit if d["kulu_usd"] is not None]
    tyokalut = {}
    for d in rivit:
        tyokalut[d["tyokalu"]] = tyokalut.get(d["tyokalu"], 0) + 1
    ajat = sorted(_aika(d["aikaleima"]) for d in rivit)
    return {
        "tila": "ok",
        "ajot": sorted({d["ajo_id"] for d in rivit}),
        "vuorot": len(rivit),
        "kesto_s_summa": round(sum(d["kesto_s"] for d in rivit), 6),
        "seinakello_s": round((ajat[-1] - ajat[0]).total_seconds(), 6) if ajat else 0.0,
        "kulu_usd_summa": round(sum(kulut), 6) if kulut else None,  # ei yhtaan tunnettua kulua -> null
        "kulu_tiedossa_vuoroja": len(kulut),
        "kulu_null_vuoroja": len(rivit) - len(kulut),
        "tokenit_sisaan": sum(d["tokenit_sisaan"] or 0 for d in rivit),
        "tokenit_ulos": sum(d["tokenit_ulos"] or 0 for d in rivit),
        "rc_ei_nolla": sum(1 for d in rivit if d["rc"] not in (None, 0)),
        "tyokalut": dict(sorted(tyokalut.items())),
    }


def _tulosta(obj):
    print(json.dumps(obj, ensure_ascii=True, indent=1))


KAYTTO = "kaytto: python3 -m punainen.ajoloki yhteenveto LOKI | pysayta TIEDOSTO [SYY] | tarkista TIEDOSTO"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    komento = argv[0] if argv else ""
    if komento == "yhteenveto" and len(argv) == 2:
        try:
            _tulosta(yhteenveto(argv[1]))
        except Hylkays as e:
            _tulosta({"tila": "hylatty", "syy": str(e)})
            return 2
        return 0
    if komento == "pysayta" and len(argv) in (2, 3):
        try:
            uusi = pysayta(argv[1], argv[2] if len(argv) == 3 else "")
        except OSError as e:
            _tulosta({"tila": "virhe", "syy": "pysaytystiedostoa ei voi luoda (%s)" % type(e).__name__})
            return 1
        _tulosta({"tila": "pysaytetty", "uusi": uusi})
        return 0
    if komento == "tarkista" and len(argv) == 2:
        syy = _pysaytyksen_syy(argv[1])
        if syy is None:
            _tulosta({"tila": "jatketaan"})
            return 0
        _tulosta({"tila": "pysaytetty"} if syy == "pysaytystiedosto on olemassa" else {"tila": "pysaytetty", "syy": syy})
        return 2
    _tulosta({"tila": "hylatty", "syy": KAYTTO})
    return 2


if __name__ == "__main__":
    sys.exit(main())
