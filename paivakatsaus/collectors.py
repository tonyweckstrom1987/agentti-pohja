"""Lahteiden keruu paivakatsausta varten. Vain luku, ei verkkoa, vain stdlib.

Lukee VAIN tiedostoja config.SALLITUT_POLUT-hakemistojen sisalta (config.polku_sallittu ratkaisee symlinkit):
  ideat:   /opt/agentscope/ideat/*.md, tiedostot joiden paiva (nimen YYYY-MM-DD tai muokkausaika) on viimeisen 7 pv sisalla
  trendit: /opt/agentscope/trendit/out/YYYY/YYYY-MM.md (nykyinen ja edellinen kuukausi, valinnainen), osiot viimeiselta 7 pv

Puhdistus: HTML-tagit pois, vain https://github.com -linkit sailyvat, <data>-merkkijonot neutraloidaan, jaljelle jaavat
< ja > poistetaan, max 20000 tavua per lahde. Teksti paketoidaan <data>...</data>-lohkoon (epaluotettavaa dataa).
Virhe yhdessa lahteessa ei kaada muita; virheista palautetaan vain tyypin nimi.
"""
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import config

IDEAT_DIR = "/opt/agentscope/ideat"
TRENDIT_OUT = "/opt/agentscope/trendit/out"
PAIVIA = 7                      # viimeiset 7 paivaa, tanaan mukaan lukien (kuten trendit/weekly.py)
MAX_TAVUA = 20000               # per lahde
TURVALLINEN_NIMI = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.md$")
NIMEN_PAIVA = re.compile(r"^(\d{4}-\d{2}-\d{2})")
OSIO = re.compile(r"(?m)^## (\d{4}-\d{2}-\d{2})[ \t]*$")
KOHDE = re.compile(r"(?m)^- \[\d{1,3}\] ")

_HTML_LOHKO = re.compile(r"(?is)<(script|style)\b.*?</\1\s*>|<!--.*?-->")
_HTML_TAGI = re.compile(r"(?s)<[^>]*>")
_AUTOLINKKI = re.compile(r"<(https?://[^>\s]+)>")
_DATA_TAGI = re.compile(r"(?i)<\s*(/?)\s*data\s*>")
_MD_LINKKI = re.compile(r"(!?)\[([^\]\n]*)\]\(\s*([^)\s]*)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
_URL = re.compile(r"(?i)(?:https?://|ftp://|www\.)[^\s<>\"')\]]+")
LINKKI_POISTETTU = "[linkki poistettu]"


def github_https(url):
    """True vain, jos url on https://github.com/... (tasan isanta github.com, ei kayttajatietoja, portti 443 tai ei porttia)."""
    try:
        u = urlsplit(url.strip())
        return (u.scheme == "https" and u.hostname == "github.com" and u.username is None
                and u.password is None and u.port in (None, 443))
    except ValueError:
        return False


def siivoa_linkit(teksti):
    """Poistaa kaikki muut linkit kuin https://github.com. Markdown-linkista jaa linkkiteksti."""
    def md(m):
        kuva, nimi, url = m.group(1), m.group(2), m.group(3)
        if not kuva and github_https(url):
            return m.group(0)
        return nimi
    teksti = _MD_LINKKI.sub(md, teksti)
    return _URL.sub(lambda m: m.group(0) if github_https(m.group(0)) else LINKKI_POISTETTU, teksti)


def puhdista(teksti):
    """HTML pois, https://github.com -linkit pois lukien muut linkit pois, <data>-tagit neutraloitu."""
    for _ in range(5):                                         # toistetaan: <da<b>ta> -> <data> -ketjut
        uusi = _DATA_TAGI.sub(lambda m: "[/data]" if m.group(1) else "[data]", teksti)
        uusi = _AUTOLINKKI.sub(r"\1", uusi)
        uusi = _HTML_LOHKO.sub(" ", uusi)
        uusi = _HTML_TAGI.sub("", uusi)
        if uusi == teksti:
            break
        teksti = uusi
    teksti = siivoa_linkit(teksti)
    teksti = teksti.replace("<", " ").replace(">", " ")       # ei jaa tagin alkuja/loppuja, joilla voisi sulkea <data>-lohkon
    return re.sub(r"[ \t]+\n", "\n", teksti).strip()


def katkaise_tavuihin(teksti, enintaan):
    """Katkaisee lopun enintaan `enintaan` tavuun rikkomatta UTF-8-merkkia. Palauttaa (teksti, katkaistu)."""
    data = teksti.encode("utf-8")
    if len(data) <= enintaan:
        return teksti, False
    return data[:enintaan].decode("utf-8", errors="ignore"), True


def _lue_tiedosto(polku, enintaan):
    """Lukee enintaan `enintaan` tavua. Palauttaa (teksti, katkaistu); nostaa UnicodeDecodeError jos ei UTF-8."""
    with open(polku, "rb") as f:
        data = f.read(enintaan + 1)
    katkaistu = len(data) > enintaan
    data = data[:enintaan]
    try:
        return data.decode("utf-8"), katkaistu
    except UnicodeDecodeError as e:
        if katkaistu and e.reason == "unexpected end of data" and e.start >= len(data) - 3:
            return data[:e.start].decode("utf-8"), katkaistu       # katkaisu osui monitavuisen merkin keskelle
        raise


def _tulos(nimi, tila, teksti="", kohdemaara=0, katkaistu=False, ohitettuja=0, virhe=None):
    return {"nimi": nimi, "teksti": teksti, "kohdemaara": kohdemaara, "tila": tila,
            "katkaistu": katkaistu, "ohitettuja": ohitettuja, "virhe": virhe}


def _paketoi(palat, katkaistu_jo):
    runko = "\n\n".join(palat).strip()
    runko, kat = katkaise_tavuihin(runko, MAX_TAVUA)
    return f"<data>\n{runko}\n</data>", katkaistu_jo or kat


def _tiedoston_paiva(polku):
    m = NIMEN_PAIVA.match(polku.name)
    if m:
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            pass
    return config.paiva(datetime.fromtimestamp(os.stat(polku).st_mtime, timezone.utc))


def _sallittu_tiedosto(polku):
    """Tiedoston ratkaistu polku, jos se on sallittu ja tavallinen tiedosto; muuten None."""
    if not config.polku_sallittu(polku):
        return None
    p = Path(polku).resolve()
    return p if p.is_file() else None                          # FIFO, laite jne. ei ole is_file()


def keraa_ideat(hakemisto=IDEAT_DIR, tanaan=None):
    nimi = "ideat"
    tanaan = tanaan or config.paiva()
    alku = tanaan - timedelta(days=PAIVIA - 1)
    if not config.polku_sallittu(hakemisto):
        return _tulos(nimi, "ohitettu")
    hak = Path(hakemisto).resolve()
    if not hak.is_dir():
        return _tulos(nimi, "ohitettu")
    ehdokkaat = []
    for p in hak.iterdir():
        if TURVALLINEN_NIMI.match(p.name):
            ehdokkaat.append(p)
    ehdokkaat.sort(key=lambda p: p.name, reverse=True)           # uusin ensin
    palat, ohitettuja, kuluneet, katkaistu = [], 0, 0, False
    for p in ehdokkaat:
        paiva = _tiedoston_paiva(p)
        if not alku <= paiva <= tanaan:
            continue
        tiedosto = _sallittu_tiedosto(p)
        if tiedosto is None:                                    # symlink ulos, ei tavallinen tiedosto
            ohitettuja += 1
            continue
        jaljella = MAX_TAVUA - kuluneet
        if jaljella <= 0:
            katkaistu = True
            break
        try:
            teksti, kat = _lue_tiedosto(tiedosto, jaljella)
        except UnicodeDecodeError:
            ohitettuja += 1                                     # ei-UTF-8: tiedosto ohitetaan
            continue
        kuluneet += len(teksti.encode("utf-8"))
        katkaistu = katkaistu or kat
        puhdas = puhdista(teksti)
        if puhdas:
            ika = (tanaan - paiva).days
            palat.append(f"[tiedosto: {p.name}]\n[tilannekuva: {paiva.isoformat()}, ika {ika} pv]\n{puhdas}")
    if not palat:
        return _tulos(nimi, "ohitettu" if ohitettuja else "tyhja", ohitettuja=ohitettuja)
    teksti, katkaistu = _paketoi(palat, katkaistu)
    return _tulos(nimi, "ok", teksti, len(palat), katkaistu, ohitettuja)


def keraa_trendit(hakemisto=TRENDIT_OUT, tanaan=None):
    nimi = "trendit"
    tanaan = tanaan or config.paiva()
    alku = tanaan - timedelta(days=PAIVIA - 1)
    if not config.polku_sallittu(hakemisto):
        return _tulos(nimi, "ohitettu")
    edellinen = (tanaan.replace(day=1) - timedelta(days=1))
    kuukaudet = [(tanaan.year, tanaan.month), (edellinen.year, edellinen.month)]
    osiot, ohitettuja, luettu, kuluneet, katkaistu = [], 0, False, 0, False
    for vuosi, kk in kuukaudet:
        polku = Path(hakemisto) / f"{vuosi:04d}" / f"{vuosi:04d}-{kk:02d}.md"
        if not polku.exists():
            continue                                            # valinnainen: puuttuva ohitetaan
        tiedosto = _sallittu_tiedosto(polku)
        if tiedosto is None:
            ohitettuja += 1
            continue
        jaljella = MAX_TAVUA - kuluneet
        if jaljella <= 0:
            katkaistu = True
            break
        try:
            teksti, kat = _lue_tiedosto(tiedosto, jaljella)
        except UnicodeDecodeError:
            ohitettuja += 1
            continue
        luettu = True
        kuluneet += len(teksti.encode("utf-8"))
        katkaistu = katkaistu or kat
        osumat = list(OSIO.finditer(teksti))
        for i, m in enumerate(osumat):
            paiva = date.fromisoformat(m.group(1)) if _kelvollinen_paiva(m.group(1)) else None
            if paiva is None or not alku <= paiva <= tanaan:
                continue
            loppu = osumat[i + 1].start() if i + 1 < len(osumat) else len(teksti)
            osiot.append((paiva, teksti[m.start():loppu]))
    if not osiot:
        # luettu: tiedosto oli, mutta ikkunassa ei osioita (tyhja); muuten ei luettavaa lainkaan (puuttuu/hylatty -> ohitettu)
        return _tulos(nimi, "tyhja" if luettu else "ohitettu", ohitettuja=ohitettuja, katkaistu=katkaistu)
    osiot.sort(key=lambda x: x[0], reverse=True)
    puhtaat = [puhdista(t) for _, t in osiot]
    kohteita = sum(len(KOHDE.findall(t)) for t in puhtaat)
    teksti, katkaistu = _paketoi([t for t in puhtaat if t], katkaistu)
    return _tulos(nimi, "ok", teksti, kohteita, katkaistu, ohitettuja)


def _kelvollinen_paiva(teksti):
    try:
        date.fromisoformat(teksti)
        return True
    except ValueError:
        return False


def keraa_kaikki(tanaan=None, ideat_hakemisto=IDEAT_DIR, trendit_hakemisto=TRENDIT_OUT):
    """Palauttaa listan lahdekohtaisia tuloksia {nimi, teksti, kohdemaara, tila, katkaistu, ohitettuja, virhe}.
    tila: ok | tyhja | ohitettu | virhe. Virhe yhdessa lahteessa ei kaada muita (virhe-kentassa vain tyypin nimi)."""
    tulokset = []
    for nimi, keraa, hak in (("ideat", keraa_ideat, ideat_hakemisto), ("trendit", keraa_trendit, trendit_hakemisto)):
        try:
            tulokset.append(keraa(hak, tanaan))
        except Exception as e:
            tulokset.append(_tulos(nimi, "virhe", virhe=type(e).__name__))
    return tulokset
