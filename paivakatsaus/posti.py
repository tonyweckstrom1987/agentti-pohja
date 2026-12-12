"""Postilaatikon lukija: toisen agentin ehdotukset tekstitiedostoina. VAIN LUKU, vain stdlib.

Hakemisto config.posti_polku() (oletus config.POSTILAATIKKO; ylikirjoitus env PAIVAKATSAUS_POSTI, vain config.SALLITUT_LUKUPOLUT
sisalle). Tiedoston nimen pitaa tasmata tarkasti ^ideapankki-YYYY-MM-DD-<8 hex>.txt$. Kelvollinen tiedosto: tavallinen tiedosto
(lstat, ei symlink; avaus O_NOFOLLOW), enintaan POSTI_KOKO_MAX tavua, UTF-8, ei ohjaus- tai muotoilumerkkeja, yksi rivi,
nimen paivamaara 0..POSTI_IKA_MAX_PAIVIA pv vanha. Enintaan POSTI_TIEDOSTOJA_MAX tiedostoa (uusin ensin). Sisalto on epaluotettavaa:
se siivotaan render.kentta(raaka, proposals.TEKSTI_MAX):lla ja kayttoon menee vain ehdotustekstina (ei mallille, ei komennoksi).
Virheelliset tiedostot ohitetaan hiljaa; puuttuva kansio tai lukuoikeus puuttuu -> tyhja lista. Ei kirjoita, poista eika muuta mitaan.
"""
import logging
import os
import re
import stat
import unicodedata
from pathlib import Path
from datetime import date

import config
import proposals
import render

LOGGER = logging.getLogger("paivakatsaus.posti")
NIMI = re.compile(r"^ideapankki-([0-9]{4}-[0-9]{2}-[0-9]{2})-[0-9a-f]{8}\.txt$", re.ASCII)


def _nimen_paiva(nimi):
    m = NIMI.fullmatch(nimi)
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _lue_rivi(polku):
    """Tiedoston sisalto yhtena rivina tai None, jos tiedosto ei ole kelvollinen."""
    try:
        if not stat.S_ISREG(os.lstat(polku).st_mode):
            return None
        fd = os.open(polku, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > config.POSTI_KOKO_MAX:
            return None
        data = os.read(fd, config.POSTI_KOKO_MAX + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(data) > config.POSTI_KOKO_MAX:
        return None
    try:
        teksti = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if teksti.endswith("\r\n"):
        teksti = teksti[:-2]
    elif teksti.endswith("\n"):
        teksti = teksti[:-1]
    if "\n" in teksti or "\r" in teksti:
        return None
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in teksti):
        return None
    return teksti


def lue_posti_tila(nyt=None, hakemisto=None):
    """Kuten lue_posti, mutta palauttaa (tekstit, ei_lukuoikeutta). ei_lukuoikeutta on True vain, jos postilaatikko on
    olemassa mutta sita ei voi lukea (PermissionError); silloin kirjataan logging.warning kerran kutsua kohden.
    Puuttuva hakemisto tai muu virhe: ([], False), hiljaa."""
    try:
        h = config.posti_polku() if hakemisto is None else (Path(hakemisto) if config.polku_lukuun_sallittu(hakemisto) else None)
        if h is None or os.path.islink(h) or not stat.S_ISDIR(os.lstat(h).st_mode):
            return [], False
        tanaan = config.paiva(nyt)
        ehdokkaat = []
        with os.scandir(h) as it:
            for e in it:
                p = _nimen_paiva(e.name)
                if p is None:
                    continue
                ika = (tanaan - p).days
                if 0 <= ika <= config.POSTI_IKA_MAX_PAIVIA:
                    ehdokkaat.append((p, e.name))
                if len(ehdokkaat) >= config.POSTI_SKANNAUS_MAX:
                    break
    except PermissionError:
        LOGGER.warning("Postilaatikko: ei lukuoikeutta")
        return [], True
    except (OSError, ValueError):
        return [], False
    ehdokkaat.sort(key=lambda x: (-x[0].toordinal(), x[1]))
    tekstit = []
    for _, nimi in ehdokkaat:
        raaka = _lue_rivi(os.path.join(h, nimi))
        if raaka is None:
            continue
        teksti = render.kentta(raaka, proposals.TEKSTI_MAX)
        if teksti:
            tekstit.append(teksti)
            if len(tekstit) >= config.POSTI_TIEDOSTOJA_MAX:
                break
    return tekstit, False


def lue_posti(nyt=None, hakemisto=None):
    """Palauttaa siivotut ehdotustekstit (lista, uusin tiedosto ensin). hakemisto: vain testeja varten; sen pitaa silti olla
    config.SALLITUT_LUKUPOLUT-listalla."""
    return lue_posti_tila(nyt, hakemisto)[0]


def poista_kasitellyt(tekstit, hakemisto=None):
    """Poistaa tekstit, jotka ovat jo ehdotuksena tilassa PENDING tai APPROVED (EXPIRED ei esta). Posti-tiedosto on voimassa
    useita paivia, joten ilman tata hyvaksytty ehdotus luotaisiin uudelleen. Virhe -> tyhja lista (fail closed)."""
    try:
        olemassa, _ = proposals.lue_kaikki(proposals.EHDOTUKSET if hakemisto is None else hakemisto)
    except Exception:
        return []
    nahty = {e["teksti"].lower() for e in olemassa if e["tila"] in ("PENDING", "APPROVED")}
    return [t for t in tekstit if t.lower() not in nahty]
