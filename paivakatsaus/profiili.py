"""Tony-profiilin lataus ja tarkistus (vain luku, vain stdlib).

lataa_profiili() palauttaa (teksti, varoitukset). Profiiliin ei koskaan kirjoiteta.
Rakenteelliset viat (liian suuri, puuttuva osio/kentta, ei lukukelpoinen, polku ei sallittu) nostavat ProfiiliVirhe:n,
eika silloin jatketa suojaamatta. Kieltosanarivit poistetaan tekstista ja niista tulee varoitus, joka sisaltaa
vain rivinumeron. Yli 30 pv vanha `paivitetty` antaa varoituksen.
"""
import collections
import math
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

import config

PROFIILI_MAX_TAVUA = 6000
VANHENEMISRAJA_PAIVIA = 30
PAKOLLISET_OSIOT = ("tavoitteet", "prioriteetit", "projektit", "koulu", "tyyli", "rajat")
PAKOLLISET_KENTAT = ("versio", "paivitetty")

# Kieltosanat: sanarajoilla, kirjainkoosta riippumatta. Suomenkielisilla vartaloilla myos taivutetut muodot
# (salasanan, tunnukset, tunnuksia, sahkopostiosoite).
_SANAT = re.compile(
    r"(?i)(?<!\w)(?:token|api|key|password|salasana\w*|tunnu(?:s|ks)\w*|sahkoposti\w*|s\u00e4hk\u00f6posti\w*)(?!\w)")
_SAHKOPOSTI = re.compile(r"[^\s@]+@[^\s@]+")
_IP = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
_HETU = re.compile(r"(?i)(?<!\w)\d{6}[-+A-FU-Y]\d{3}[0-9A-Z]{1}(?!\w)")
# Upotetut tunnisteet ja avainmaiset merkkijonot: tunnetut etuliitteet (sk-, ghp_ ym.), Bearer, JWT, PEM-otsikko, Telegram-bottitunnus,
# 40+ merkin hex (git/sha), pitka numerotunniste (9+ numeroa) seka pitkat satunnaiset merkkijonot (ks. _satunnainen_jono).
_TUNNISTEET = re.compile(
    r"(?<!\w)(?:sk-[A-Za-z0-9_\-]{8,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_\-]{16,}"
    r"|xox[abposr]-[A-Za-z0-9\-]{10,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{30,}"
    r"|eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})")
_PEM = re.compile(r"-----BEGIN [A-Z0-9 ]+-----")
_BEARER = re.compile(r"(?i)(?<!\w)bearer\s+\S+")
_TELEGRAM_TUNNUS = re.compile(r"(?<!\w)\d{6,}:[A-Za-z0-9_\-]{20,}")
_HEX = re.compile(r"(?<![0-9A-Za-z])[0-9a-fA-F]{40,}(?![0-9A-Za-z])")
_PITKA_NUMERO = re.compile(r"(?<![\w.])\d{9,}(?![\w.])")
_JONO = re.compile(r"[A-Za-z0-9+/=_\-]{24,}")
_KAANNOS = re.compile(r"(?=[A-Za-z][0-9]|[0-9][A-Za-z])")           # kirjain-numero-vaihdokset (satunnaisissa tunnisteissa paljon)
_KIELLETYT = (_SANAT, _SAHKOPOSTI, _IP, _HETU, _TUNNISTEET, _PEM, _BEARER, _TELEGRAM_TUNNUS, _HEX, _PITKA_NUMERO)
_OSIO = re.compile(r"^##\s+(\S+)\s*$")
_KENTTA = re.compile(r"^([A-Za-z_]+):\s*(.*?)\s*$")


class ProfiiliVirhe(Exception):
    """Profiilia ei voi kayttaa turvallisesti. Viesti ei sisalla profiilin sisaltoa eika salaisuuksia."""


def _entropia(t):
    laskuri, n = collections.Counter(t), len(t)
    return -sum(v / n * math.log2(v / n) for v in laskuri.values())


def _satunnainen_jono(rivi):
    """True, jos rivilla on 24+ merkin avainmainen jono: sisaltaa kirjaimia, vahintaan 3 kirjain-numero-vaihdosta (tai '+'/'=', tai 40+
    merkkia ja isot+pienet+numerot) ja entropia >= 3.3 bit/merkki. Tavalliset sanat, CamelCase-nimet, polut ja ajan-/versiotekstit eivat tayta ehtoja."""
    for m in _JONO.finditer(rivi):
        t = m.group(0)
        if not re.search(r"[A-Za-z]", t):
            continue
        pitka_sekoitus = len(t) >= 40 and all(re.search(p, t) for p in (r"[A-Z]", r"[a-z]", r"[0-9]"))      # 40+ merkkia: isot, pienet ja numerot
        if len(_KAANNOS.findall(t)) < 3 and not re.search(r"[+=]", t) and not pitka_sekoitus:
            continue
        if _entropia(t) >= 3.3:
            return True
    return False


def rivi_kielletty(rivi):
    return any(r.search(rivi) for r in _KIELLETYT) or _satunnainen_jono(rivi)


def polku_asetuksista(env=None):
    """PROFIILI_POLKU ymparistosta; polun pitaa olla config.SALLITUT_POLUT-hakemistossa (config.polku_sallittu)."""
    env = os.environ if env is None else env
    arvo = (env.get("PROFIILI_POLKU") or "").strip()
    if not arvo:
        raise ProfiiliVirhe("PROFIILI_POLKU puuttuu")
    return arvo


def _lue(polku):
    if not config.polku_sallittu(polku):
        raise ProfiiliVirhe("Profiilin polku ei ole config.SALLITUT_POLUT-listalla")
    p = Path(polku).resolve()
    try:
        if not p.is_file():
            raise ProfiiliVirhe("Profiili ei ole tavallinen tiedosto")
        with open(p, "rb") as f:
            data = f.read(PROFIILI_MAX_TAVUA + 1)
    except ProfiiliVirhe:
        raise
    except OSError as e:
        raise ProfiiliVirhe(f"Profiilia ei voi lukea ({type(e).__name__})") from None
    if len(data) > PROFIILI_MAX_TAVUA:
        raise ProfiiliVirhe(f"Profiili on liian suuri (yli {PROFIILI_MAX_TAVUA} tavua)")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ProfiiliVirhe("Profiili ei ole kelvollista UTF-8-tekstia") from None


def _etuosa(rivit):
    """Palauttaa (kentat, etuosan_loppuindeksi). Etuosa: ensimmainen rivi '---' ... seuraava '---'."""
    if not rivit or rivit[0].strip() != "---":
        raise ProfiiliVirhe("Profiilista puuttuu etuosa (---)")
    kentat = {}
    for i in range(1, len(rivit)):
        if rivit[i].strip() == "---":
            return kentat, i
        m = _KENTTA.match(rivit[i])
        if m:
            kentat[m.group(1).lower()] = m.group(2)
    raise ProfiiliVirhe("Profiilin etuosaa ei suljettu (---)")


def tarkista_teksti(teksti, nyt=None):
    """Palauttaa (siivottu_teksti, varoitukset) tai nostaa ProfiiliVirhe."""
    nyt = nyt or config.paiva()
    alkuperaiset = teksti.splitlines()
    varoitukset, jaljella = [], []
    for numero, rivi in enumerate(alkuperaiset, start=1):
        if rivi_kielletty(rivi):
            varoitukset.append(f"rivi {numero} poistettu")        # vain rivinumero, ei sisaltoa
        else:
            jaljella.append(rivi)
    kentat, loppu = _etuosa(jaljella)
    for nimi in PAKOLLISET_KENTAT:
        if not kentat.get(nimi):
            raise ProfiiliVirhe(f"Etuosasta puuttuu kentta: {nimi}")
    try:
        paivitetty = date.fromisoformat(kentat["paivitetty"])
    except ValueError:
        raise ProfiiliVirhe("Kentta 'paivitetty' ei ole muodossa YYYY-MM-DD") from None
    osiot = {m.group(1).lower() for m in (_OSIO.match(r) for r in jaljella[loppu + 1:]) if m}
    puuttuvat = [o for o in PAKOLLISET_OSIOT if o not in osiot]
    if puuttuvat:
        raise ProfiiliVirhe("Profiilista puuttuu osio: " + ", ".join(puuttuvat))
    ika = (nyt - paivitetty).days
    if ika > VANHENEMISRAJA_PAIVIA:
        varoitukset.append(f"profiili on vanhentunut ({ika} pv, raja {VANHENEMISRAJA_PAIVIA} pv)")
    return "\n".join(jaljella) + "\n", varoitukset


def lataa_profiili(polku=None, env=None, nyt=None):
    """Lukee profiilin (polku tai PROFIILI_POLKU), tarkistaa sen ja palauttaa (teksti, varoitukset).
    Ei kirjoita mitaan. Mika tahansa tarkistamaton tila nostaa ProfiiliVirhe:n."""
    polku = polku if polku is not None else polku_asetuksista(env)
    return tarkista_teksti(_lue(polku), nyt)
