"""Agentin tiedostotyokalut: lue, kirjoita, listaa ja valmis. Vain oma tyokansio.

Ei verkkoa, ei aliprosesseja, ei koodin ajoa. Rakennetesti varmistaa, ettei tama moduuli tuo
urllib-, socket-, http- eika subprocess-moduuleja. Poistotyokalua ei ole.

Verkkotyokalut hae ja sivu (A1101) eivat avaa yhteytta itse: ne kutsuvat vain parametrina annettua hakuistuntoa
(`verkko`, aivo.verkkohaku.Hakuistunto), joka kulkee vartijan ja hakuvalittajan kautta. Ilman istuntoa ne
palauttavat virheen.
Ajotyokalu komento (R2) ei myoskaan aja mitaan itse: se kutsuu vain parametrina annettua ajoistuntoa (`ajo`,
aivo.komentoistunto.Komentoistunto), joka kulkee ajokontin komentovalittajan kautta. Ilman istuntoa se palauttaa
virheen. Komentoja ei suodateta (A1222); turva tulee ajokontin eristyksesta.
Kaikki virheet palautetaan Tulos-oliona; mikaan mallin antama arvo ei nosta poikkeusta ulos.
"""
import os
import re
from dataclasses import dataclass

from . import polut
from .polut import PolkuVirhe

RAJA_LUKU = 64 * 1024        # tavua kerralla
RAJA_RIVIT = 500             # listaus ja luettavat rivit
RAJA_RAPORTTI = 20 * 1024    # valmis(raportti), merkkia


class TyokaluVirhe(Exception):
    """Virheellinen argumentti. Viesti on turvallinen nayttaa mallille."""


@dataclass(frozen=True)
class Tulos:
    ok: bool
    teksti: str
    valmis: bool = False


def puhdista(teksti):
    """Tekee ohjausmerkeista nakyvia (\\xNN); rivinvaihto ja sarkain sailyvat."""
    ulos = []
    for c in teksti:
        o = ord(c)
        if c in "\n\t" or (o >= 32 and o != 127 and not 0x80 <= o < 0xA0):
            ulos.append(c)
        else:
            ulos.append("\\x%02x" % o)
    return "".join(ulos)


def _kokonaisluku(arvo, nimi, pienin, suurin):
    if isinstance(arvo, bool) or not isinstance(arvo, int):
        raise TyokaluVirhe(nimi + " pitaa olla kokonaisluku")
    if not pienin <= arvo <= suurin:
        raise TyokaluVirhe("%s pitaa olla valilla %d-%d" % (nimi, pienin, suurin))
    return arvo


def _tarkista_avaimet(arg, sallitut):
    outo = set(arg) - set(sallitut)
    if outo:
        raise TyokaluVirhe("tuntemattomia argumentteja")


def lue(juuri, arg):
    _tarkista_avaimet(arg, ("polku", "alku", "rivit"))
    osat = polut.jasenna_polku(arg.get("polku"))
    alku = _kokonaisluku(arg.get("alku", 0), "alku", 0, 10**9)
    rivit = _kokonaisluku(arg.get("rivit", 200), "rivit", 1, RAJA_RIVIT)
    kansio = polut.avaa_kansio(juuri, osat[:-1])
    try:
        tila = polut.tarkista_tiedosto(kansio, osat[-1])
        if tila is None:
            raise PolkuVirhe("tiedostoa ei ole")
        if tila.st_size > polut.RAJA_TIEDOSTO:
            raise PolkuVirhe("tiedosto on liian suuri luettavaksi")
        try:
            fd = os.open(osat[-1], os.O_RDONLY | os.O_NOFOLLOW, dir_fd=kansio)
        except OSError:
            raise PolkuVirhe("tiedosto ei aukea (linkki?)") from None
    finally:
        os.close(kansio)
    with os.fdopen(fd, "rb") as f:
        raaka = f.read(polut.RAJA_TIEDOSTO + 1)
    if len(raaka) > polut.RAJA_TIEDOSTO:
        raise PolkuVirhe("tiedosto on liian suuri luettavaksi")
    try:
        teksti = raaka.decode("utf-8")
    except UnicodeDecodeError:
        raise TyokaluVirhe("tiedosto ei ole UTF-8-tekstia") from None
    kaikki = teksti.splitlines()
    valittu = kaikki[alku:alku + rivit]
    ulos = []
    koko = 0
    katkaistu = False
    for r in valittu:
        r = puhdista(r)
        koko += len(r.encode("utf-8")) + 1
        if koko > RAJA_LUKU:
            katkaistu = True
            break
        ulos.append(r)
    loppu = alku + len(ulos)
    teksti_ulos = "\n".join(ulos)
    if katkaistu or loppu < len(kaikki):
        teksti_ulos += "\n[luettu rivit %d-%d / %d; jatka alku=%d]" % (alku, loppu, len(kaikki), loppu)
    return Tulos(True, teksti_ulos)


def kirjoita(juuri, arg):
    _tarkista_avaimet(arg, ("polku", "sisalto"))
    osat = polut.jasenna_polku(arg.get("polku"))
    polut.tarkista_paate(osat)
    sisalto = arg.get("sisalto")
    if not isinstance(sisalto, str):
        raise TyokaluVirhe("sisalto pitaa olla merkkijono")
    try:
        data = sisalto.encode("utf-8")
    except UnicodeEncodeError:
        raise TyokaluVirhe("sisalto ei ole kelvollista UTF-8-tekstia") from None
    if b"\x00" in data:
        raise TyokaluVirhe("sisalto sisaltaa NUL-merkin")
    try:
        kansio = polut.avaa_kansio(juuri, osat[:-1])
    except polut.KansioPuuttuu:
        # uusi tiedosto uuteen kansioon: tila tarkistetaan ennen kansioiden luontia,
        # jotta hylatty kirjoitus ei jata tyhjia kansioita
        polut.tarkista_tila(juuri, len(data), None)
        kansio = polut.avaa_kansio(juuri, osat[:-1], luo=True)
    nimi = osat[-1]
    valiaikainen = polut.valiaikainen_nimi()
    try:
        vanha = polut.tarkista_tiedosto(kansio, nimi)
        polut.tarkista_tila(juuri, len(data), None if vanha is None else vanha.st_size)
        try:
            fd = os.open(valiaikainen, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=kansio)
        except OSError:
            raise PolkuVirhe("kirjoitus ei onnistu") from None
        try:
            with os.fdopen(fd, "wb") as f:
                polut.lukitse_valiaikainen(f.fileno())   # lukko pysyy, kunnes tiedosto on nimetty
                f.write(data)
                f.flush()
                os.replace(valiaikainen, nimi, src_dir_fd=kansio, dst_dir_fd=kansio)
        except BaseException:
            try:
                os.unlink(valiaikainen, dir_fd=kansio)
            except OSError:
                pass
            raise
    finally:
        os.close(kansio)
    return Tulos(True, "kirjoitettu %s (%d tavua)" % ("/".join(osat), len(data)))


def listaa(juuri, arg):
    _tarkista_avaimet(arg, ("polku",))
    osat = polut.jasenna_polku(arg.get("polku", ""), salli_tyhja=True)
    kansio = polut.avaa_kansio(juuri, osat)
    rivit = []
    try:
        with os.scandir(kansio) as it:
            kohteet = sorted(it, key=lambda e: e.name)
            for e in kohteet:
                nimi = puhdista(e.name)
                tila = e.stat(follow_symlinks=False)
                if e.is_symlink():
                    rivit.append("l " + nimi)
                elif e.is_dir(follow_symlinks=False):
                    rivit.append("d " + nimi + "/")
                else:
                    rivit.append("f %s %d" % (nimi, tila.st_size))
    finally:
        os.close(kansio)
    if len(rivit) > RAJA_RIVIT:
        yli = len(rivit) - RAJA_RIVIT
        rivit = rivit[:RAJA_RIVIT] + ["[%d rivia pois]" % yli]
    return Tulos(True, "\n".join(rivit) if rivit else "(tyhja)")


def valmis(juuri, arg):
    _tarkista_avaimet(arg, ("raportti",))
    raportti = arg.get("raportti")
    if not isinstance(raportti, str) or not raportti.strip():
        raise TyokaluVirhe("raportti puuttuu")
    if len(raportti.encode("utf-8", "replace")) > RAJA_RAPORTTI:
        raise TyokaluVirhe("raportti on liian pitka (enintaan %d kt)" % (RAJA_RAPORTTI // 1024))
    return Tulos(True, raportti, valmis=True)


TYOKALUT = {"lue": lue, "kirjoita": kirjoita, "listaa": listaa, "valmis": valmis}
RAJA_SIVU_MALLILLE = 30_000  # merkkia; sama kuin hakuvalittajan tekstiraja


def hae(verkko, arg):
    _tarkista_avaimet(arg, ("lauseke",))
    lauseke = arg.get("lauseke")
    if not isinstance(lauseke, str) or not lauseke.strip():
        raise TyokaluVirhe("lauseke puuttuu")
    tulokset = verkko.hae(lauseke)
    if not tulokset:
        return Tulos(True, "(ei tuloksia)")
    rivit = ["%d. %s\n   %s\n   %s" % (r["n"], puhdista(r["otsikko"]), puhdista(r["url"]), puhdista(r["ote"]))
             for r in tulokset]
    return Tulos(True, "\n".join(rivit) + "\n[sivu-tyokalulle kelpaavat vain nama osoitteet sellaisinaan]")


def sivu(verkko, arg):
    _tarkista_avaimet(arg, ("url",))
    url = arg.get("url")
    if not isinstance(url, str) or not url:
        raise TyokaluVirhe("url puuttuu")
    s = verkko.sivu(url)
    teksti = puhdista(s["teksti"])[:RAJA_SIVU_MALLILLE]
    return Tulos(True, "lahde [%d] %s\n%s%s" % (s["n"], puhdista(s["url"]), teksti,
                                              "\n[katkaistu]" if s.get("katkaistu") else ""))


VERKKOTYOKALUT = {"hae": hae, "sivu": sivu}


def _verkko(nimi, arg, verkko):
    if verkko is None:
        return Tulos(False, "verkkohaku ei ole kaytossa tassa tehtavassa")
    if not isinstance(arg, dict):
        return Tulos(False, "arg pitaa olla JSON-olio")
    try:
        return VERKKOTYOKALUT[nimi](verkko, arg)
    except TyokaluVirhe as e:
        return Tulos(False, str(e))
    except Exception as e:  # HakuVirhe: viesti on lyhyt koodi (esim. vartija_kysy); muut: vain tyypin nimi
        koodi = str(e) if type(e).__name__ == "HakuVirhe" else ""
        if HAKUKOODI_RE.match(koodi):       # vain koodin muotoinen teksti mallille, ei koskaan vapaata tekstia
            return Tulos(False, "haku: " + koodi + _VIHJE.get(koodi, ""))
        return Tulos(False, "sisainen virhe (" + type(e).__name__ + ")")


# Mallille paastetaan vain verkkohaun tunnetut kiinteat koodit, ei yleista [a-z0-9_]-muotoa (pienilla kirjaimilla
# kirjoitettu hex-avain tai tunniste ei saa kulkea mallille). Lahteet: verkkohaku.py:n ja agentti/malli.py:n
# raise HakuVirhe(...) -kohdat seka hakuvalittajan (isanta/hakukontti/hakuvalittaja.py) Virhe-koodit, jotka
# verkkohaku.laheta valittaa sellaisinaan. Uusi koodi lisataan tahan; test_verkkohaku tarkistaa lahteet.
_HAKUKOODIT = frozenset((
    # verkkohaku.py ja agentti/malli.py
    "osoite_ei_kelpaa", "avaimen_oikeudet", "avain_ei_kelpaa", "polku_ei_sallittu", "vastaus_liian_suuri",
    "vastaus_ei_kelpaa", "lauseke_puuttuu", "lauseke_liian_pitka", "lauseke_ei_kelpaa", "hakulokin_kansio_ei_kelpaa",
    "vartija_esta", "vartija_kysy", "url_ei_tuloksissa", "url_estetty", "askelraja_lahella",
    # hakuvalittaja.py (HTTP-virheen runko {"virhe": koodi})
    "aikaraja", "http_tila", "json_ei_kelpaa", "kiireinen", "lauseke_estetty", "lauseke_ohjausmerkki",
    "liian_monta_ohjausta", "liian_suuri", "metodi_ei_sallittu", "ohjaus_ilman_kohdetta", "osoite_ei_sallittu",
    "pakkaus_ei_tuettu", "pituus_puuttuu", "portti_ei_sallittu", "pyynto_liian_suuri", "reitti_ei_kaytossa",
    "reitti_poikki", "reitti_tuntematon", "searxng_vastaus_liian_suuri", "searxng_virhe", "sisainen",
    "sisaltotyyppi_ei_sallittu", "sivu_ei_saatavilla", "tls_virhe", "tunnistus", "tunnus_ei_kelpaa",
    "tuntematon_polku", "url_ei_kelpaa", "url_ei_sallittu", "vain_https", "vain_json",
))
# "yhteysvirhe (%s)", "avain_puuttuu (%s)" ja "hakuloki (%s)" % type(e).__name__: vain poikkeusluokan nimen muoto
_POIKKEUSTYYPPI = (r"(?:[A-Z][A-Za-z]{0,30}(?:Error|Exception)|timeout|RemoteDisconnected|IncompleteRead"
                   r"|InvalidURL|BadStatusLine|LineTooLong)")
HAKUKOODI_RE = re.compile(r"\A(?:%s|http_[1-5][0-9]{2}|(?:yhteysvirhe|avain_puuttuu|hakuloki) \(%s\))\Z"
                          % ("|".join(sorted(_HAKUKOODIT)), _POIKKEUSTYYPPI))


_VIHJE = {
    "vartija_kysy": " (vartija merkitsi lausekkeen; muotoile yleisempi lauseke ilman nimia, paikkoja tai tunnisteita)",
    "vartija_esta": " (lausekkeessa on estetty tietotyyppi; tata ei voi ohittaa)",
    "url_ei_tuloksissa": " (hae ensin; vain taman tehtavan hakutulosten osoitteet kelpaavat sellaisinaan)",
    "askelraja_lahella": " (mallikutsuja on jaljella vain tarkastukselle; kirjoita raportti ja kutsu valmis)",
}


RAJA_KOMENTO = 4000          # merkkia; sama kuin komentovalittajan KOMENTO_MAX_MERKKIA (testi tarkistaa)
AIKARAJA_MIN_S = 1
AIKARAJA_MAX_S = 600         # sama kuin komentovalittajan AIKARAJA_MAX_S (testi tarkistaa)


def komento(ajo, arg):
    _tarkista_avaimet(arg, ("komento", "aikaraja_s"))
    teksti = arg.get("komento")
    if not isinstance(teksti, str) or not teksti.strip():
        raise TyokaluVirhe("komento puuttuu")
    if len(teksti) > RAJA_KOMENTO:
        raise TyokaluVirhe("komento on liian pitka (enintaan %d merkkia)" % RAJA_KOMENTO)
    if "\x00" in teksti:
        raise TyokaluVirhe("komento sisaltaa NUL-merkin")
    aikaraja = _kokonaisluku(arg.get("aikaraja_s"), "aikaraja_s", AIKARAJA_MIN_S, AIKARAJA_MAX_S)
    return Tulos(True, ajo.komento(teksti, aikaraja))


AJOTYOKALUT = {"komento": komento}

# Mallille paastetaan vain komentoistunnon ja komentovalittajan tunnetut kiinteat koodit. Lahteet: aivo/komentoistunto.py
# (raise KomentoVirhe(...)) ja aivo/komentovalittaja.py (raise Virhe(...)); test_komentoistunto tarkistaa lahteet.
_KOMENTOKOODIT = frozenset((
    # komentoistunto.py
    "osoite_ei_kelpaa", "tunnuksen_oikeudet", "tunnus_ei_kelpaa", "komento_puuttuu", "komento_liian_pitka",
    "komento_ei_kelpaa", "aikaraja_ei_kelpaa", "vastaus_ei_kelpaa", "vastaus_liian_suuri", "polku_ei_sallittu",
    "ei_aloitettu", "tulosteloki_oikeudet",
    # komentovalittaja.py (HTTP-virheen runko {"virhe": koodi})
    "nollaus_puuttuu", "nollaus_ei_kelpaa", "tunniste_ei_kelpaa", "tunniste_ei_tasmaa", "tunniste_kaytetty",
    "ei_istuntoa", "tila_ei_kirjoitettavissa", "lopetus_epaonnistui", "kaynnistys_epaonnistui", "tuntematon_polku",
    "tunnistus", "pituus_puuttuu", "pyynto_liian_suuri", "vain_json", "json_ei_kelpaa", "kiireinen", "sisainen",
    "metodi_ei_sallittu",
))
KOMENTOKOODI_RE = re.compile(r"(?:%s|http_[1-5][0-9]{2}|(?:yhteysvirhe|tunnus_puuttuu) \(%s\))"
                             % ("|".join(sorted(_KOMENTOKOODIT)), _POIKKEUSTYYPPI))
_AJOVIHJE = {
    "ei_istuntoa": " (ajokontin istunto ei ole voimassa; komentoja ei voi ajaa ennen nollausta)",
    "lopetus_epaonnistui": " (edellisen komennon prosesseja jai eloon; ajokontti pitaa nollata)",
    "kiireinen": " (edellinen komento on viela kaynnissa)",
}


def _ajo(nimi, arg, ajo):
    if ajo is None:
        return Tulos(False, "komentojen ajo ei ole kaytossa tassa tehtavassa")
    if not isinstance(arg, dict):
        return Tulos(False, "arg pitaa olla JSON-olio")
    try:
        return AJOTYOKALUT[nimi](ajo, arg)
    except TyokaluVirhe as e:
        return Tulos(False, str(e))
    except Exception as e:  # KomentoVirhe: viesti on lyhyt koodi; muut: vain tyypin nimi
        koodi = str(e) if type(e).__name__ == "KomentoVirhe" else ""
        if KOMENTOKOODI_RE.fullmatch(koodi):   # vain koodin muotoinen teksti mallille, ei koskaan vapaata tekstia
            return Tulos(False, "komento: " + koodi + _AJOVIHJE.get(koodi, ""))
        return Tulos(False, "sisainen virhe (" + type(e).__name__ + ")")


def suorita(juuri, nimi, arg, verkko=None, ajo=None):
    """Ajaa yhden tyokalun tyokansiossa `juuri`. Ei nosta poikkeusta: virhe tulee Tulos(ok=False)-oliona.
    `verkko` = hakuistunto tai None (hae ja sivu eivat ole kaytossa).
    `ajo` = ajoistunto (aivo.komentoistunto.Komentoistunto) tai None (komento ei ole kaytossa)."""
    if nimi in VERKKOTYOKALUT:
        return _verkko(nimi, arg, verkko)
    if nimi in AJOTYOKALUT:
        return _ajo(nimi, arg, ajo)
    toiminto = TYOKALUT.get(nimi)
    if toiminto is None:
        return Tulos(False, "tuntematon tyokalu")
    if not isinstance(arg, dict):
        return Tulos(False, "arg pitaa olla JSON-olio")
    try:
        return toiminto(juuri, arg)
    except (PolkuVirhe, TyokaluVirhe) as e:
        return Tulos(False, str(e))
    except OSError:
        return Tulos(False, "tiedostovirhe")
    except Exception as e:  # mallin arvo ei saa kaataa silmukkaa; vain tyypin nimi (ei viestia)
        return Tulos(False, "sisainen virhe (" + type(e).__name__ + ")")
