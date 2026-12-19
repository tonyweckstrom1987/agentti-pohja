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
import stat
import sys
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


def _raise_oserror(viesti):
    raise OSError(viesti)


def _kahvan_polku(fd):
    """Avatun kahvan todellinen polku. Linux: /proc/self/fd; macOS: fcntl F_GETPATH; muut alustat: OSError (fail closed)."""
    if sys.platform == "darwin":
        import fcntl                                           # vain macOS:lla (ei kaikilla alustoilla)
        puskuri = fcntl.fcntl(fd, getattr(fcntl, "F_GETPATH", None) or _raise_oserror("F_GETPATH puuttuu"), bytes(1024))
        polku = os.fsdecode(puskuri.split(b"\0", 1)[0])
        if not polku:
            raise OSError("F_GETPATH palautti tyhjan polun")
        return polku
    return os.readlink(f"/proc/self/fd/{fd}")                  # OSError (ei /proc:ia) -> avaus hylataan; ei polkupohjaista varakeinoa


def _avaa_turvallisesti(polku):
    """Avaa tiedoston vain luettavaksi ilman symlinkin seuraamista (O_NOFOLLOW) ja tarkistaa AVATUN kahvan:
    tavallinen tiedosto (fstat) ja ratkaistu polku sallitun hakemiston sisalla (Linux /proc/self/fd, macOS F_GETPATH; muulla alustalla avaus hylataan).
    Tama sulkee TOCTOU-raon: tarkistus tehdaan juuri sille tiedostolle, jota luetaan. Palauttaa fd:n tai nostaa OSError."""
    fd = os.open(polku, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("ei tavallinen tiedosto")
        oikea = _kahvan_polku(fd)
        if not config.polku_sallittu(oikea):
            raise OSError("sallitun polun ulkopuolella")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _lue_tiedosto(polku, enintaan):
    """Lukee enintaan `enintaan` tavua. Palauttaa (teksti, katkaistu); nostaa UnicodeDecodeError jos ei UTF-8
    ja OSError, jos tiedostoa ei voi avata turvallisesti (symlink, ei tavallinen tiedosto, sallitun ulkopuolella)."""
    fd = _avaa_turvallisesti(polku)
    try:
        osat, luettu = [], 0
        while luettu < enintaan + 1:
            pala = os.read(fd, enintaan + 1 - luettu)
            if not pala:
                break
            osat.append(pala)
            luettu += len(pala)
        data = b"".join(osat)
    finally:
        os.close(fd)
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
    """Palauttaa (<data>-lohko, katkaistu, mukana, runko): `mukana` = kuinka moni pala alkaa katkaisun jalkeen jaaneessa
    tekstissa; `runko` = katkaistu teksti ilman <data>-kehyksia (kohdemaara lasketaan siita)."""
    runko = "\n\n".join(palat).strip()
    runko, kat = katkaise_tavuihin(runko, MAX_TAVUA)
    pituus, alku, mukana = len(runko.encode("utf-8")), 0, 0
    for pala in palat:
        if alku < pituus:
            mukana += 1
        alku += len(pala.encode("utf-8")) + 2
    return f"<data>\n{runko}\n</data>", katkaistu_jo or kat, mukana, runko


def _nimen_paiva(polku):
    """Tiedoston paiva nimen alusta (YYYY-MM-DD) tai None. Ei kosketa tiedostojarjestelmaan."""
    m = NIMEN_PAIVA.match(polku.name)
    if m:
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            pass
    return None


def _sallittu_tiedosto(polku):
    """Tiedoston ratkaistu polku, jos se on sallittu ja tavallinen tiedosto; muuten None (myos rikkinainen symlink)."""
    try:
        if not config.polku_sallittu(polku):
            return None
        p = Path(polku).resolve()
        return p if p.is_file() else None                      # FIFO, laite jne. ei ole is_file()
    except (OSError, RuntimeError, ValueError):
        return None


def _mtime_paiva(tiedosto):
    """Muokkauspaiva. Kutsutaan vasta allowlist-tarkistuksen jalkeen; OSError -> None (vain tama tiedosto ohitetaan)."""
    try:
        return config.paiva(datetime.fromtimestamp(os.stat(tiedosto).st_mtime, timezone.utc))
    except OSError:
        return None


def keraa_ideat(hakemisto=IDEAT_DIR, tanaan=None):
    nimi = "ideat"
    tanaan = tanaan or config.paiva()
    alku = tanaan - timedelta(days=PAIVIA - 1)
    if not config.polku_sallittu(hakemisto):
        return _tulos(nimi, "ohitettu")
    hak = Path(hakemisto).resolve()
    if not hak.is_dir():
        return _tulos(nimi, "ohitettu")
    ehdokkaat, ohitettuja = [], 0
    for p in hak.iterdir():
        if not TURVALLINEN_NIMI.match(p.name):
            continue
        paiva = _nimen_paiva(p)
        tiedosto = None
        if paiva is None:                                       # ei paivaa nimessa: mtime, mutta vasta allowlistin jalkeen
            tiedosto = _sallittu_tiedosto(p)
            paiva = _mtime_paiva(tiedosto) if tiedosto is not None else None
            if paiva is None:                                   # symlink ulos, rikkinainen linkki, ei tavallinen tiedosto
                ohitettuja += 1
                continue
        if not alku <= paiva <= tanaan:
            continue
        ehdokkaat.append((paiva, p.name, p, tiedosto))
    ehdokkaat.sort(key=lambda e: (e[0], e[1]), reverse=True)    # uusin ensin: paiva, sitten nimi
    palat, kuluneet, katkaistu = [], 0, False
    for paiva, _, p, tiedosto in ehdokkaat:
        if tiedosto is None:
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
        except (UnicodeDecodeError, OSError):
            ohitettuja += 1                                     # ei-UTF-8 tai ei turvallisesti avattavissa: vain tama ohitetaan
            continue
        kuluneet += len(teksti.encode("utf-8"))
        katkaistu = katkaistu or kat
        puhdas = puhdista(teksti)
        if puhdas:
            ika = (tanaan - paiva).days
            palat.append(f"[tiedosto: {p.name}]\n[tilannekuva: {paiva.isoformat()}, ika {ika} pv]\n{puhdas}")
    if not palat:
        return _tulos(nimi, "ohitettu" if ohitettuja else "tyhja", ohitettuja=ohitettuja)
    teksti, katkaistu, mukana, _ = _paketoi(palat, katkaistu)
    return _tulos(nimi, "ok", teksti, mukana, katkaistu, ohitettuja)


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
        if not os.path.lexists(polku):
            continue                                            # valinnainen: puuttuva ohitetaan (rikkinainen symlink ei ole puuttuva)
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
        except (UnicodeDecodeError, OSError):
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
    teksti, katkaistu, _, runko = _paketoi([t for t in puhtaat if t], katkaistu)
    kohteita = len(KOHDE.findall(runko))                        # lasketaan katkaisun JALKEEN, vain mukaan jaaneet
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
