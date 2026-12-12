"""Telegram-lahetys (Bot API, https://api.telegram.org, vain stdlib).

laheta(teksti) lahettaa viestin AINA config.lue_asetukset():n TELEGRAM_CHAT_ID:lle (vastaanottajaa ei voi antaa parametrina).
Ei parse_modea, disable_web_page_preview=true. 2 uudelleenyritysta lyhyella viiveella (verkkovirheet, 429, 5xx).
Lukkotiedosto arkisto/YYYY-MM-DD.sent luodaan vasta onnistuneen lahetyksen jalkeen ja estaa kaksoislahetyksen.
Jos lukkoa ei voi tarkistaa tai kirjoittaa, viestia EI laheteta. Virheissa on vain tyypin nimi ja HTTP-koodi
(ei tokenia, osoitetta eika vastauksen sisaltoa).

  python3 -B send.py --dry-run < viesti.txt     # tulostaa viestin, ei laheta, ei kirjoita lukkoa
  python3 -B send.py < viesti.txt               # lahettaa (vaatii ymparistomuuttujat, ks. config.py)
"""
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import config

TELEGRAM_API = "https://api.telegram.org"
UUDELLEENYRITYKSIA = 2
VIIVE = 2.0                      # sekuntia yritysten valilla
AIKAKATKAISU = 15
VASTAUS_MAX = 256 * 1024


class SendVirhe(Exception):
    """Lahetys epaonnistui. Viesti: kiinteat tekstit, tyypin nimi ja HTTP-koodi."""


class SendLukkoVirhe(SendVirhe):
    """Viesti LAHETETTIIN, mutta lukkoa ei voitu kirjoittaa: sama paiva voisi lahettaa uudelleen (tuplalahetyksen riski).
    Ei ole SendEstetty: viesti on perilla."""


class SendEstetty(SendVirhe):
    """Viestia EI lahetetty (lukko tai viesti ei kelpaa); mitaan ei kutsuttu."""


_LUKON_NIMI = re.compile(r"^[a-z][a-z0-9-]{0,24}$")


def _lukon_polku(arkisto, paiva, nimi=None):
    """Oletus: YYYY-MM-DD.sent. Nimetty lukko (esim. 'ilmoitus'): YYYY-MM-DD.<nimi>; ei koske paivan varsinaista lukkoa."""
    return Path(arkisto) / f"{paiva.isoformat()}.{nimi or 'sent'}"


def _lukittu(polku):
    """True, jos lukko on olemassa. Muu virhe kuin 'ei ole' -> SendEstetty (ei voi tarkistaa)."""
    try:
        os.lstat(polku)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        raise SendEstetty("Lukkoa ei voi tarkistaa; viestia ei laheteta") from None


def onko_lahetetty(arkisto=config.ARKISTO, nyt=None):
    """True, jos tanaan on jo lahetetty (lukko olemassa). Nostaa SendEstetty, jos lukkoa ei voi tarkistaa."""
    return _lukittu(_lukon_polku(arkisto, config.paiva(nyt)))


def _voi_kirjoittaa(arkisto):
    """Varmistaa ennen lahetysta, etta lukon voi kirjoittaa (tilapaistiedosto samassa hakemistossa, siivotaan pois)."""
    try:
        Path(arkisto).mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=arkisto, prefix=".lukkotesti")
        try:
            os.write(fd, b"x")
            os.fsync(fd)
        finally:
            os.close(fd)
            os.unlink(tmp)
    except OSError:
        raise SendEstetty("Lukkoa ei voi kirjoittaa; viestia ei laheteta") from None


def _kirjoita_lukko(polku, aika):
    tmp = polku.with_name(polku.name + f".tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(aika.isoformat(timespec="seconds") + "\n")        # vain aikaleima: ei viestia, ei tunnisteita
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, polku)
    except BaseException:
        if tmp.exists():
            tmp.unlink()
        raise


def post(url, runko):
    """Oikea HTTP-kutsu. Testeissa korvataan http-parametrilla. Palauttaa jasennetyn JSON-vastauksen."""
    pyynto = urllib.request.Request(url, data=json.dumps(runko).encode("utf-8"), method="POST",
                                    headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(pyynto, timeout=AIKAKATKAISU) as r:
        return json.loads(r.read(VASTAUS_MAX + 1)[:VASTAUS_MAX])


def _yrita_uudelleen(e):
    if isinstance(e, urllib.error.HTTPError):
        return e.code == 429 or e.code >= 500
    return True                                                    # verkkovirheet, aikakatkaisut, jasennysvirheet


def laheta(teksti, *, asetukset=None, env=None, http=None, arkisto=config.ARKISTO, nyt=None, dry_run=False, viive=VIIVE,
           tuloste=None, lukko_nimi=None):
    """Palauttaa 'lahetetty', 'jo_lahetetty' tai 'dry-run'. Nostaa SendEstetty (ei lahetetty) tai SendVirhe."""
    if not isinstance(teksti, str) or not teksti.strip():
        raise SendEstetty("Tyhja viesti; ei laheteta")
    if len(teksti) > config.VIESTI_MAX_MERKKEJA:
        raise SendEstetty(f"Viesti ylittaa katon ({config.VIESTI_MAX_MERKKEJA} merkkia); ei laheteta")
    if lukko_nimi is not None and not (isinstance(lukko_nimi, str) and _LUKON_NIMI.match(lukko_nimi) and lukko_nimi != "sent"):
        raise SendEstetty("Virheellinen lukon nimi; ei laheteta")
    aika = nyt or datetime.now(timezone.utc)
    paiva = config.paiva(aika)
    if dry_run:
        print(teksti, file=tuloste or sys.stdout)
        return "dry-run"
    a = asetukset or config.lue_asetukset(env)                      # AsetusVirhe: puuttuvat muuttujat (vain nimet)
    lukko = _lukon_polku(arkisto, paiva, lukko_nimi)
    if _lukittu(lukko):
        return "jo_lahetetty"
    _voi_kirjoittaa(arkisto)
    url = f"{TELEGRAM_API}/bot{a.telegram_token}/sendMessage"
    runko = {"chat_id": a.telegram_chat_id, "text": teksti, "disable_web_page_preview": True}
    viimeinen = None
    for yritys in range(UUDELLEENYRITYKSIA + 1):
        try:
            vastaus = (http or post)(url, runko)
            if not isinstance(vastaus, dict) or vastaus.get("ok") is not True:
                raise ValueError("ok != true")
            break
        except urllib.error.HTTPError as e:
            viimeinen = f"HTTPError (HTTP {e.code})"
            jatka = _yrita_uudelleen(e)
        except Exception as e:
            viimeinen = type(e).__name__
            jatka = True
        if not jatka or yritys == UUDELLEENYRITYKSIA:
            raise SendVirhe(f"Lahetys epaonnistui: {viimeinen}") from None
        time.sleep(viive)
    try:
        _kirjoita_lukko(lukko, aika)                                # vasta onnistuneen lahetyksen jalkeen
    except OSError:
        raise SendLukkoVirhe("Viesti lahetettiin, mutta lukkoa ei voitu kirjoittaa (tarkista arkisto/ ennen seuraavaa ajoa)") from None
    return "lahetetty"


def main(argv=None, stdin=None):
    argv = sys.argv[1:] if argv is None else argv
    dry = "--dry-run" in argv
    if [a for a in argv if a != "--dry-run"]:
        print("Kaytto: send.py [--dry-run] < viesti.txt", file=sys.stderr)
        return 2
    teksti = (stdin or sys.stdin).read().strip()
    try:
        tulos = laheta(teksti, dry_run=dry)
    except config.AsetusVirhe as e:
        print(f"Asetusvirhe: {e}", file=sys.stderr)
        return 2
    except SendEstetty as e:
        print(f"Ei lahetetty: {e}", file=sys.stderr)
        return 3
    except SendLukkoVirhe as e:
        print(f"Varoitus: {e}", file=sys.stderr)
        return 4
    except SendVirhe as e:
        print(f"Virhe: {e}", file=sys.stderr)
        return 1
    if tulos != "dry-run":
        print(tulos)
    return 0


if __name__ == "__main__":
    sys.exit(main())
