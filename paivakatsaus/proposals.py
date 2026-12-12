"""Ehdotukset: malli ehdottaa, koodi kirjoittaa tiedostot, Tony hyvaksyy (vain merkinta). Vain stdlib.

Tiedostot: ehdotukset/PENDING-YYYY-MM-DD-N.md. Tila on tiedoston sisalla (PENDING | APPROVED | EXPIRED); tiedoston
nimi ei muutu. Numero N (1-9999) tulee KASVAVASTA laskurista (ehdotukset/numerolaskuri.txt) eika koskaan kierratetaan:
hyvaksytyn tai vanhentuneen ehdotuksen numeroa ei anneta uudelle, joten vanha viesti ("/hyvaksy 3") ei voi osua uuteen
ehdotukseen. Kun numero 9999 on kaytetty, uusia ehdotuksia ei luoda (ProposalVirhe) ennen kuin Tony paattaa jatkosta.

approve(n) vain MERKITSEE ehdotuksen APPROVED:ksi ja kirjaa tapahtuman lokiin ilman sisaltoa. Se ei suorita mitaan.
Yli 7 pv vanhat PENDING-ehdotukset merkitaan EXPIRED (ei poistoa). APPROVED/EXPIRED ei muutu takaisin.
Kirjoitukset ovat atomisia (tmp + os.replace) ja rajattuina ehdotukset/-hakemistoon: symlinkit hylataan.

kasittele_komento(chat_id, teksti) on pelkka funktio (ei kytketty bottiin): hyvaksyy VAIN muodon "/hyvaksy <1-9999>"
ja VAIN TELEGRAM_CHAT_ID:sta; kaikki muu ohitetaan hiljaa (None).
"""
import contextlib
import fcntl
import os
import re
import stat
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config
import render

EHDOTUKSET = config.EHDOTUKSET
LOKI = config.LOKI
TEKSTI_MAX = 140
VANHENEMISRAJA_PAIVIA = 7
NUMERO_MAX = 9999
LASKURI = "numerolaskuri.txt"
LUKKO_ODOTUS_S = 10.0
TILAT = ("PENDING", "APPROVED", "EXPIRED")
KOMENTO_MAX_PITUUS = 32

_NIMI = re.compile(r"^PENDING-(\d{4}-\d{2}-\d{2})-([1-9][0-9]{0,3})\.md$")
_KOMENTO = re.compile(r"/hyvaksy ([1-9][0-9]{0,3})", re.ASCII)
_OTSIKKO = re.compile(r"^# Ehdotus ([1-9][0-9]{0,3})$")
_KENTTA = re.compile(r"^(tila|luotu|hyvaksytty|vanhentui): (.+)$")
_LASKURI_ARVO = re.compile(r"[0-9]{1,6}\n?")


class ProposalVirhe(Exception):
    """Ehdotusten kasittely epaonnistui. Viesti on kiintea teksti, ei sisaltoa."""


# ---------------------------------------------------------------- polut ja tiedostot

def _hakemisto(hakemisto):
    """Tarkistaa, etta hakemisto on sallittu eika symlink. Palauttaa Path-olion."""
    h = Path(hakemisto)
    if h.is_symlink() or not config.polku_sallittu(h):
        raise ProposalVirhe("Hakemisto ei ole sallittu")
    h.mkdir(parents=True, exist_ok=True)
    if h.is_symlink() or not h.is_dir():
        raise ProposalVirhe("Hakemisto ei ole sallittu")
    return h


def _turvallinen_tiedosto(hakemisto, nimi):
    """Palauttaa polun, jos tiedosto on tavallinen (ei symlink) ja hakemiston sisalla; muuten None."""
    p = Path(hakemisto) / nimi
    try:
        st = os.lstat(p)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or p.parent.resolve() != Path(hakemisto).resolve():
        return None
    return p


def _atominen_kirjoitus(hakemisto, nimi, teksti):
    kohde = Path(hakemisto) / nimi
    if kohde.is_symlink():
        raise ProposalVirhe("Symlink hylatty")
    tmp = Path(hakemisto) / f".tmp-{os.getpid()}-{nimi}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(teksti)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, kohde)
    except BaseException:
        if tmp.exists():
            tmp.unlink()
        raise


def _muodosta(n, tila, luotu, teksti, **lisakentat):
    rivit = [f"# Ehdotus {n}", f"tila: {tila}", f"luotu: {luotu}"]
    rivit += [f"{k}: {v}" for k, v in lisakentat.items() if v]
    return "\n".join(rivit) + f"\n\n{teksti}\n"


def _jasenna(sisalto, paiva_nimesta, n_nimesta):
    """Palauttaa ehdotussanakirjan tai None, jos tiedosto ei ole kelvollinen."""
    rivit = sisalto.split("\n")
    m = _OTSIKKO.match(rivit[0]) if rivit else None
    if not m or int(m.group(1)) != n_nimesta:
        return None
    kentat, i = {}, 1
    while i < len(rivit) and rivit[i] != "":
        k = _KENTTA.match(rivit[i])
        if not k:
            return None
        kentat[k.group(1)] = k.group(2)
        i += 1
    teksti = "\n".join(rivit[i + 1:]).strip()
    if kentat.get("tila") not in TILAT or "luotu" not in kentat or not teksti or "\n" in teksti or len(teksti) > TEKSTI_MAX:
        return None
    try:
        luotu = datetime.fromisoformat(kentat["luotu"])
    except ValueError:
        return None
    if luotu.tzinfo is None or config.paiva(luotu).isoformat() != paiva_nimesta:
        return None
    return {"n": n_nimesta, "tila": kentat["tila"], "luotu": luotu.astimezone(timezone.utc), "paiva": paiva_nimesta,
            "teksti": teksti, "kentat": kentat}


def lue_kaikki(hakemisto=EHDOTUKSET):
    """Palauttaa (ehdotukset, rikkinaiset). rikkinaiset = lista (paiva, n) tiedostoista, joita ei voi jasentaa
    (niiden numeroita ei kayteta uudelleen)."""
    h = _hakemisto(hakemisto)
    ehdotukset, rikki = [], []
    for p in sorted(h.iterdir()):
        m = _NIMI.match(p.name)
        if not m:
            continue
        paiva, n = m.group(1), int(m.group(2))
        tiedosto = _turvallinen_tiedosto(h, p.name)
        if tiedosto is None:                                    # symlink tms.: hylataan, numero varattuna
            rikki.append((paiva, n))
            continue
        try:
            e = _jasenna(tiedosto.read_text(encoding="utf-8"), paiva, n)
        except (OSError, UnicodeDecodeError):
            e = None
        if e is None:
            rikki.append((paiva, n))
        else:
            e["nimi"] = p.name
            ehdotukset.append(e)
    return ehdotukset, rikki


def _nyt(nyt):
    return (nyt or datetime.now(timezone.utc)).astimezone(timezone.utc)


# ---------------------------------------------------------------- tilanmuutokset

def _siirto(e, uusi_tila, hakemisto, nyt):
    """PENDING -> APPROVED | EXPIRED. Muita siirtymia ei ole: terminaalitilat eivat palaa takaisin."""
    if e["tila"] != "PENDING" or uusi_tila not in ("APPROVED", "EXPIRED"):
        raise ProposalVirhe("Tilasiirtyma ei ole sallittu")
    lisa = {"hyvaksytty": nyt.isoformat(timespec="seconds")} if uusi_tila == "APPROVED" else {"vanhentui": nyt.isoformat(timespec="seconds")}
    sisalto = _muodosta(e["n"], uusi_tila, e["kentat"]["luotu"], e["teksti"], **lisa)
    _atominen_kirjoitus(hakemisto, e["nimi"], sisalto)


def vanhenna(nyt=None, hakemisto=EHDOTUKSET):
    """Merkitsee yli 7 pv vanhat PENDING-ehdotukset EXPIRED:ksi. Palauttaa vanhentuneiden numerot."""
    aika = _nyt(nyt)
    h = _hakemisto(hakemisto)
    ehdotukset, _ = lue_kaikki(h)
    vanhentuneet = []
    for e in ehdotukset:
        if e["tila"] == "PENDING" and (config.paiva(aika) - config.paiva(e["luotu"])).days > VANHENEMISRAJA_PAIVIA:
            _siirto(e, "EXPIRED", h, aika)
            vanhentuneet.append(e["n"])
    return vanhentuneet


def _kirjaa_loki(loki, aika, tapahtuma, n):
    """Lisaa lokiin yhden rivin ILMAN sisaltoa (vain aika, tapahtuma ja numero). Ei seuraa symlinkkeja."""
    rivi = f"{aika.isoformat(timespec='seconds')} proposals {tapahtuma} n={n}\n"
    fd = os.open(loki, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    try:
        os.write(fd, rivi.encode("ascii"))
    finally:
        os.close(fd)


def approve(n, nyt=None, hakemisto=EHDOTUKSET, loki=LOKI):
    """Merkitsee avoimen ehdotuksen numerolla n APPROVED:ksi. EI suorita mitaan. Palauttaa {"n", "tila"} tai None,
    jos avointa ehdotusta ei ole (tai numero on virheellinen / epaselva).

    Tapahtuma kirjataan lokiin ENNEN merkintaa; jos lokia ei voi kirjoittaa, hyvaksyntaa ei tehda."""
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= NUMERO_MAX:
        return None
    aika = _nyt(nyt)
    h = _hakemisto(hakemisto)
    vanhenna(aika, h)                                           # vanhentunutta ei voi hyvaksya
    ehdotukset, _ = lue_kaikki(h)
    osumat = [e for e in ehdotukset if e["tila"] == "PENDING" and e["n"] == n]
    if len(osumat) != 1:                                        # ei loydy tai epaselva
        return None
    try:
        _kirjaa_loki(loki, aika, "approve", n)
    except OSError:
        raise ProposalVirhe("Lokia ei voi kirjoittaa; hyvaksyntaa ei tehty") from None
    try:
        _siirto(osumat[0], "APPROVED", h, aika)
    except (OSError, ProposalVirhe):
        try:
            _kirjaa_loki(loki, aika, "approve-epaonnistui", n)
        except OSError:
            pass
        raise ProposalVirhe("Hyvaksynnan merkinta epaonnistui") from None
    return {"n": n, "tila": "APPROVED"}


# ---------------------------------------------------------------- luonti

@contextlib.contextmanager
def _numerolukko(h):
    """Yksinomainen fcntl.flock-lukko numerolaskurille (numerolaskuri.txt.lock): rinnakkaiset luonnit saavat eri numerot."""
    polku = Path(h) / (LASKURI + ".lock")
    try:
        fd = os.open(polku, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o644)
    except OSError:
        raise ProposalVirhe("Numerolaskurin lukkoa ei voi ottaa") from None
    try:
        raja = time.monotonic() + LUKKO_ODOTUS_S
        while time.monotonic() < raja:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.02)
            except OSError:
                raise ProposalVirhe("Numerolaskurin lukkoa ei voi ottaa") from None
        else:
            raise ProposalVirhe("Numerolaskurin lukko on varattu")
        try:
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        os.close(fd)


def _viimeisin_numero(h, ehdotukset, rikki):
    """Viimeksi kaytetty numero = max(laskuritiedosto, kaikkien ehdotustiedostojen numerot (mika tahansa tila, myos rikkinaiset)).
    Laskuri ei siis voi menna taaksepain, vaikka tiedosto puuttuisi tai sita pienennettaisiin. Rikkinainen laskuri -> ProposalVirhe."""
    laskuri = 0
    polku = Path(h) / LASKURI
    try:
        st = os.lstat(polku)
    except FileNotFoundError:
        st = None
    except OSError:
        raise ProposalVirhe("Numerolaskuria ei voi lukea") from None
    if st is not None:
        if not stat.S_ISREG(st.st_mode):
            raise ProposalVirhe("Numerolaskuri ei ole tavallinen tiedosto")
        try:
            teksti = polku.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise ProposalVirhe("Numerolaskuria ei voi lukea") from None
        if not _LASKURI_ARVO.fullmatch(teksti):
            raise ProposalVirhe("Numerolaskuri on rikki")
        laskuri = int(teksti)
    return max([laskuri, 0] + [e["n"] for e in ehdotukset] + [n for _, n in rikki])


def suunnittele(tekstit, nyt=None, hakemisto=EHDOTUKSET):
    """Vain luku: laskee, mitka ehdotukset luotaisiin ja milla numeroilla (ei kirjoita mitaan, ei merkitse vanhentuneita
    tiedostoihin eika kasvata laskuria; vanhentuneet huomioidaan muistissa). Palauttaa [{"n", "teksti", "nimi"}].
    Nostaa ProposalVirhe, jos numerot 1-9999 on kaytetty loppuun eika yhtaan ehdotusta mahdu."""
    aika = _nyt(nyt)
    h = _hakemisto(hakemisto)
    ehdotukset, rikki = lue_kaikki(h)
    ehdotukset = [dict(e, tila="EXPIRED") if e["tila"] == "PENDING" and (config.paiva(aika) - config.paiva(e["luotu"])).days > VANHENEMISRAJA_PAIVIA else e
                  for e in ehdotukset]
    viimeisin = _viimeisin_numero(h, ehdotukset, rikki)
    paiva = config.paiva(aika).isoformat()
    suunnitelma, loppu = [], False
    for raaka in tekstit or []:
        teksti = render.kentta(raaka, TEKSTI_MAX) if isinstance(raaka, str) else ""
        if not teksti:
            continue
        if any(e["tila"] == "PENDING" and e["teksti"].lower() == teksti.lower() for e in ehdotukset):
            continue                                            # sama ehdotus on jo avoinna
        if viimeisin >= NUMERO_MAX:
            loppu = True
            break
        viimeisin += 1
        ehdotukset.append({"n": viimeisin, "tila": "PENDING", "paiva": paiva, "teksti": teksti})
        suunnitelma.append({"n": viimeisin, "teksti": teksti, "nimi": f"PENDING-{paiva}-{viimeisin}.md"})
    if loppu and not suunnitelma:
        raise ProposalVirhe("Ehdotusnumerot loppu (1-9999 kaytetty); numeroita ei kierrateta")
    return suunnitelma


def luo_ehdotukset(tekstit, nyt=None, hakemisto=EHDOTUKSET):
    """Kirjoittaa mallin ehdotukset PENDING-tiedostoiksi. Teksti siivotaan (ei HTML:aa, linkkeja, Markdownia) ja
    rajataan 140 merkkiin; tyhjat ja jo avoinna olevat samat tekstit ohitetaan. Merkitsee ensin vanhentuneet.
    Numerot otetaan kasvavasta laskurista lukon sisalla; laskuri kirjoitetaan ENNEN tiedostoja, joten numero ei koskaan
    palaa kayttoon. Palauttaa luotujen ehdotusten sanakirjat {"n", "teksti", "nimi"}."""
    aika = _nyt(nyt)
    h = _hakemisto(hakemisto)
    with _numerolukko(h):
        vanhenna(aika, h)
        suunnitelma = suunnittele(tekstit, aika, h)
        if suunnitelma:
            _atominen_kirjoitus(h, LASKURI, f"{suunnitelma[-1]['n']}\n")
        luodut = []
        for e in suunnitelma:
            _atominen_kirjoitus(h, e["nimi"], _muodosta(e["n"], "PENDING", aika.isoformat(timespec="seconds"), e["teksti"]))
            luodut.append(e)
    return luodut


def avoimet(hakemisto=EHDOTUKSET):
    """Avoimet (PENDING) ehdotukset numerojarjestyksessa: [{"n", "teksti"}]."""
    ehdotukset, _ = lue_kaikki(hakemisto)
    return [{"n": e["n"], "teksti": e["teksti"]} for e in sorted((e for e in ehdotukset if e["tila"] == "PENDING"), key=lambda e: e["n"])]


# ---------------------------------------------------------------- Telegram-komento

def kasittele_komento(chat_id, teksti, *, asetukset=None, env=None, nyt=None, hakemisto=EHDOTUKSET, loki=LOKI):
    """Hyvaksyy VAIN muodon '/hyvaksy <1-9999>' ja VAIN jos chat_id on TELEGRAM_CHAT_ID. Kaikki muu -> None (hiljaa).
    Palauttaa lyhyen vahvistustekstin, kun komento tuli omistajalta ja oli kelvollinen. Ei kytketty mihinkaan pollaukseen."""
    try:
        if isinstance(chat_id, bool) or not isinstance(chat_id, (int, str)) or not isinstance(teksti, str):
            return None
        if len(teksti) > KOMENTO_MAX_PITUUS:
            return None
        m = _KOMENTO.fullmatch(teksti.strip())
        if not m:
            return None
        a = asetukset or config.lue_asetukset(env)
        if str(chat_id) != a.telegram_chat_id:                  # tarkka vertailu, ei siivousta
            return None
        n = int(m.group(1))
        tulos = approve(n, nyt=nyt, hakemisto=hakemisto, loki=loki)
        if tulos is None:
            return f"Ei avointa ehdotusta numerolla {n}"
        return f"Hyvaksytty: ehdotus {n} (vain merkinta, mitaan ei suoriteta)"
    except Exception:
        return None
