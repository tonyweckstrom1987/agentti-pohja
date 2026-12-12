#!/usr/bin/env python3
"""Punainen V1: kohdealueportti (scope gate). Paattaa, saako Punainen-agentti ottaa yhteyden kohteeseen.

Portti ei tee yhtaan verkkopyyntoa kohteeseen. Se vain paattaa. Ainoa verkkotoiminto on listalla
olevan nimen DNS-ratkaisu (ratkaisija on vaihdettavissa, testeissa mockattu).

Periaatteet:
- Oletus on kielto. Tyhja, puuttuva tai rikkinainen lista hylkaa kaiken.
- Nimi ratkaistaan, ja JOKAISEN palautetun osoitteen pitaa olla listalla (DNS rebinding -suoja).
  Paatos palauttaa tarkistetut osoitteet, jotta kutsuja yhdistaa juuri niihin eika ratkaise nimea uudelleen.
- IP-literaalien temput hylataan: desimaali (2130706433), oktaali (0177.0.0.1), heksa (0x7f.0.0.1),
  lyhennetyt muodot (127.1), IPv6:n sisaan upotettu IPv4 (::ffff:127.0.0.1, 6to4, Teredo, NAT64) ja zone id (%eth0).
- Loopback, link-local, maarittelematon, multicast ja broadcast sallitaan vain, jos listan verkko on kokonaan
  kyseisen erikoislohkon sisalla (esim. 127.0.0.1/32). 0.0.0.0/0 ei siis avaa loopbackia.
- Metadata-osoitteet (169.254.169.254, 100.100.100.200, 192.0.0.192, fd00:ec2::254, fd20:ce::254)
  sallitaan vain tasmalleen yksittaisena osoitteena listalla (/32 tai /128).
- URL:n kayttajatieto (user@host) ja muut skeemat kuin http/https/tcp hylataan.

Listan muoto (JSON):
  {"verkot": ["192.0.2.0/24", "192.0.2.50"], "portit": [3000, 443], "nimet": ["juice.lab"]}
  "portit": "*" sallii kaikki portit (vain silloin pelkka osoite ilman porttia kelpaa).

Komentorivi:
  python3 -m punainen.scope_portti --lista <json> tarkista <kohde>
  Paluukoodi 0 = sallittu, 2 = hylatty, 1 = virhe. Tuloste on yksi ASCII-lokirivi.
  Paluukoodi 0 tulee vain sallitusta kohteesta: argparse-poistuminen (myos -h/--help) on aina 1,
  ja ohje tulostuu stderr:iin, jotta stdout pysyy lokirivina.
"""
import argparse
import contextlib
import ipaddress
import json
import re
import socket
import sys
from urllib.parse import urlsplit

SALLITUT_SKEEMAT = {"http": 80, "https": 443, "tcp": None}

# Erikoislohkot: osoite naista sallitaan vain, jos listan verkko on kokonaan lohkon sisalla.
ERIKOISLOHKOT = [ipaddress.ip_network(v) for v in (
    "0.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "224.0.0.0/4", "255.255.255.255/32",
    "::/128", "::1/128", "fe80::/10", "ff00::/8",
)]
# Metadata-osoitteet: sallitaan vain tasmalleen yksittaisena osoitteena listalla.
# AWS/GCP/Azure/OCI 169.254.169.254, Alibaba 100.100.100.200, Oracle Cloud Classic 192.0.0.192,
# AWS IPv6 fd00:ec2::254, GCP IPv6 fd20:ce::254.
METADATA = {ipaddress.ip_address(v) for v in (
    "169.254.169.254", "100.100.100.200", "192.0.0.192", "fd00:ec2::254", "fd20:ce::254",
)}
# IPv6-verkot, joiden sisaan on upotettu IPv4-osoite (IPv4-compatible, NAT64).
UPOTETTU_IPV4 = [ipaddress.ip_network(v) for v in ("::/96", "64:ff9b::/96", "64:ff9b:1::/48")]

_NIMI_OSA = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_NUMEROMAINEN = re.compile(r"^(0x[0-9a-f]*|[0-9]+)$")
_PORTTI = re.compile(r"^[0-9]{1,5}$")


class ListaVirhe(Exception):
    """Sallittujen lista on puuttuva, tyhja tai rikkinainen."""


class Paatos(tuple):
    """Paatos on pari (sallittu, syy), joten `ok, syy = tarkista(...)` toimii.

    Lisaksi: osoitteet (tuple tarkistetuista IP-osoitteista merkkijonoina), isanta ja portti.
    """

    def __new__(cls, sallittu, syy, osoitteet=(), isanta=None, portti=None):
        olio = super().__new__(cls, (bool(sallittu), str(syy)))
        olio.osoitteet = tuple(osoitteet) if sallittu else ()
        olio.isanta = isanta
        olio.portti = portti
        return olio

    @property
    def sallittu(self):
        return self[0]

    @property
    def syy(self):
        return self[1]


class Lista:
    """Jasennetty sallittujen lista. Rakentaja heittaa ListaVirheen, jos lista on tyhja tai rikkinainen."""

    def __init__(self, data):
        if not isinstance(data, dict):
            raise ListaVirhe("lista ei ole JSON-olio")
        tuntemattomat = set(data) - {"verkot", "portit", "nimet", "kuvaus"}
        if tuntemattomat:
            raise ListaVirhe("tuntematon kentta")
        verkot = data.get("verkot", [])
        nimet = data.get("nimet", [])
        portit = data.get("portit")
        if not isinstance(verkot, list) or not isinstance(nimet, list):
            raise ListaVirhe("verkot ja nimet pitaa olla listoja")
        self.verkot = []
        for v in verkot:
            if not isinstance(v, str):
                raise ListaVirhe("verkko ei ole merkkijono")
            try:
                verkko = ipaddress.ip_network(v.strip(), strict=True)
            except ValueError:
                raise ListaVirhe("virheellinen verkko") from None
            if "%" in v:
                raise ListaVirhe("zone id listalla")
            self.verkot.append(verkko)
        self.nimet = set()
        for n in nimet:
            if not isinstance(n, str):
                raise ListaVirhe("nimi ei ole merkkijono")
            normi = _normalisoi_nimi(n)
            if normi is None:
                raise ListaVirhe("virheellinen nimi")
            self.nimet.add(normi)
        if portit == "*":
            self.portit = "*"
        elif isinstance(portit, list) and portit:
            self.portit = set()
            for p in portit:
                if isinstance(p, bool) or not isinstance(p, int) or not 1 <= p <= 65535:
                    raise ListaVirhe("virheellinen portti")
                self.portit.add(p)
        else:
            raise ListaVirhe("portit puuttuu tai on tyhja")
        if not self.verkot:
            raise ListaVirhe("verkot on tyhja")


def lataa_lista(polku):
    """Lukee listan tiedostosta. Heittaa ListaVirheen kaikissa virhetilanteissa."""
    try:
        with open(polku, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise ListaVirhe("listaa ei voi lukea: " + type(e).__name__) from None
    return Lista(data)


def _normalisoi_nimi(nimi):
    """Palauttaa pienaakkosnimen ilman loppupistetta tai None, jos nimi ei ole kelvollinen ASCII-DNS-nimi."""
    n = nimi.strip().lower()
    if n.endswith("."):
        n = n[:-1]
    if not n or len(n) > 253 or not n.isascii():
        return None
    osat = n.split(".")
    if not all(_NIMI_OSA.match(o) for o in osat):
        return None
    if _NUMEROMAINEN.match(osat[-1]):
        return None  # numeroon paattyva nimi tulkitaan IPv4-literaaliksi (WHATWG URL)
    return n


def _jasenna_kohde(kohde):
    """Palauttaa (isanta, portti_tai_None). Heittaa ValueErrorin syyn kanssa."""
    if not isinstance(kohde, str) or not kohde:
        raise ValueError("tyhja kohde")
    if any(ord(c) < 0x21 or ord(c) == 0x7f for c in kohde) or "\\" in kohde:
        raise ValueError("kohteessa on valilyonti, ohjausmerkki tai kenoviiva")
    if "://" in kohde:
        osat = urlsplit(kohde)
        skeema = osat.scheme.lower()
        if skeema not in SALLITUT_SKEEMAT:
            raise ValueError("skeema ei ole sallittu")
        verkkosijainti = osat.netloc
        oletusportti = SALLITUT_SKEEMAT[skeema]
    else:
        # nimi:portti tai nimi:portti/polku ei ole skeema; kaikki muu "x:..." on.
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?![0-9]*$|[0-9]+/)", kohde) and not _nayttaa_ipv6(kohde):
            raise ValueError("skeema ei ole sallittu")
        verkkosijainti = kohde.split("/", 1)[0]
        oletusportti = None
    if "@" in verkkosijainti:
        raise ValueError("kayttajatieto (user@host) ei ole sallittu")
    if not verkkosijainti:
        raise ValueError("isanta puuttuu")
    if verkkosijainti.startswith("["):
        loppu = verkkosijainti.find("]")
        if loppu < 0:
            raise ValueError("hakasulku puuttuu")
        isanta = verkkosijainti[1:loppu]
        lopuke = verkkosijainti[loppu + 1:]
        if lopuke and not lopuke.startswith(":"):
            raise ValueError("virheellinen isanta")
        porttiteksti = lopuke[1:] if lopuke else None
    elif _nayttaa_ipv6(verkkosijainti):
        isanta, porttiteksti = verkkosijainti, None
    elif ":" in verkkosijainti:
        isanta, porttiteksti = verkkosijainti.rsplit(":", 1)
    else:
        isanta, porttiteksti = verkkosijainti, None
    if not isanta:
        raise ValueError("isanta puuttuu")
    if porttiteksti is None or porttiteksti == "":
        if porttiteksti == "":
            raise ValueError("tyhja portti")
        portti = oletusportti
    else:
        if not _PORTTI.match(porttiteksti):
            raise ValueError("virheellinen portti")
        portti = int(porttiteksti)
        if not 1 <= portti <= 65535:
            raise ValueError("portti alueen ulkopuolella")
    return isanta, portti


def _nayttaa_ipv6(teksti):
    return teksti.count(":") >= 2 and "[" not in teksti and "/" not in teksti


def _upotettu_ipv4(ip):
    """True, jos IPv6-osoitteen sisaan on upotettu IPv4 (mapped, 6to4, Teredo, NAT64, IPv4-compatible).

    Yhteinen tarkistus literaali- ja DNS-polulle, jotta polut eivat voi erota toisistaan.
    :: ja ::1 eivat ole upotuksia; ne kasitellaan erikoislohkoina. IPv4-osoite palauttaa False.
    """
    if not isinstance(ip, ipaddress.IPv6Address):
        return False
    if ip.ipv4_mapped is not None or ip.sixtofour is not None or ip.teredo is not None:
        return True
    return ip not in ipaddress.ip_network("::/127") and any(ip in v for v in UPOTETTU_IPV4)


def _tarkista_literaali(isanta):
    """Palauttaa ip_address-olion, None jos isanta on nimi. Heittaa ValueErrorin, jos literaali on temppu."""
    if "%" in isanta:
        raise ValueError("zone id ei ole sallittu")
    if ":" in isanta:
        try:
            ip = ipaddress.IPv6Address(isanta)
        except ValueError:
            raise ValueError("virheellinen IPv6-osoite") from None
        if _upotettu_ipv4(ip):
            raise ValueError("IPv6:n sisaan upotettu IPv4 ei ole sallittu")
        return ip
    pieni = isanta.lower()
    if pieni.endswith("."):
        pieni = pieni[:-1]
    viimeinen = pieni.split(".")[-1]
    if _NUMEROMAINEN.match(viimeinen):
        try:
            ip = ipaddress.IPv4Address(pieni)
        except ValueError:
            raise ValueError("IP-literaalin temppu (desimaali, oktaali, heksa tai lyhenne)") from None
        if str(ip) != pieni:
            raise ValueError("IP-literaali ei ole kanonisessa muodossa")
        return ip
    return None


def _osoite_listalla(ip, lista):
    """Palauttaa (ok, syy) yksittaiselle osoitteelle."""
    if _upotettu_ipv4(ip):
        return False, "osoite %s: IPv6:n sisaan upotettu IPv4" % ip
    sopivat = [v for v in lista.verkot if v.version == ip.version and ip in v]
    if not sopivat:
        return False, "osoite %s ei ole listalla" % ip
    if ip in METADATA:
        if any(v.num_addresses == 1 for v in sopivat):
            return True, ""
        return False, "metadata-osoite %s sallitaan vain yksittaisena listalla" % ip
    lohkot = [b for b in ERIKOISLOHKOT if b.version == ip.version and ip in b]
    if lohkot:
        lohko = lohkot[0]
        if any(v.subnet_of(lohko) for v in sopivat):
            return True, ""
        return False, "erikoisosoite %s (loopback/link-local/tms.) ei ole erikseen listalla" % ip
    return True, ""


def oletusratkaisija(nimi):
    """Ratkaisee nimen kaikiksi osoitteiksi (IPv4 ja IPv6). Palauttaa listan merkkijonoja."""
    tulos = socket.getaddrinfo(nimi, None, proto=socket.IPPROTO_TCP)
    return sorted({r[4][0] for r in tulos})


def tarkista(kohde, lista, ratkaisija=None):
    """Paattaa kohteen. Palauttaa Paatos-olion, joka purkautuu pariksi (sallittu, syy).

    lista: Lista-olio, dict tai None (None ja rikkinainen lista = kielto).
    ratkaisija: funktio nimi -> osoitteet (oletus socket.getaddrinfo).
    """
    if not isinstance(lista, Lista):
        try:
            if lista is None:
                raise ListaVirhe("lista puuttuu")
            lista = Lista(lista)
        except ListaVirhe as e:
            return Paatos(False, "lista virheellinen: %s" % e)
    try:
        isanta, portti = _jasenna_kohde(kohde)
        ip = _tarkista_literaali(isanta)
    except ValueError as e:
        return Paatos(False, str(e))

    if portti is None:
        if lista.portit != "*":
            return Paatos(False, "portti puuttuu (lista rajaa portit)", isanta=isanta)
    elif lista.portit != "*" and portti not in lista.portit:
        return Paatos(False, "portti %d ei ole listalla" % portti, isanta=isanta, portti=portti)

    if ip is not None:
        ok, syy = _osoite_listalla(ip, lista)
        if not ok:
            return Paatos(False, syy, isanta=isanta, portti=portti)
        return Paatos(True, "osoite listalla", [str(ip)], isanta=isanta, portti=portti)

    nimi = _normalisoi_nimi(isanta)
    if nimi is None:
        return Paatos(False, "virheellinen nimi", isanta=isanta, portti=portti)
    if nimi not in lista.nimet:
        # Listaamatonta nimea ei edes ratkaista.
        return Paatos(False, "nimi ei ole listalla", isanta=nimi, portti=portti)
    try:
        raa_at = list((ratkaisija or oletusratkaisija)(nimi))
    except Exception as e:  # noqa: BLE001 - fail closed, vain tyypin nimi
        return Paatos(False, "nimen ratkaisu epaonnistui: %s" % type(e).__name__, isanta=nimi, portti=portti)
    if not raa_at:
        return Paatos(False, "nimi ei ratkea mihinkaan osoitteeseen", isanta=nimi, portti=portti)
    osoitteet = []
    for r in raa_at:
        teksti = str(r)
        try:
            if "%" in teksti:
                raise ValueError("zone id")
            a = ipaddress.ip_address(teksti)
        except ValueError:
            return Paatos(False, "ratkaisu palautti kelvottoman osoitteen", isanta=nimi, portti=portti)
        ok, syy = _osoite_listalla(a, lista)
        if not ok:
            return Paatos(False, "DNS: " + syy, isanta=nimi, portti=portti)
        osoitteet.append(str(a))
    return Paatos(True, "nimi listalla ja kaikki osoitteet listalla", sorted(set(osoitteet)),
                  isanta=nimi, portti=portti)


def _ascii(teksti):
    return str(teksti).encode("ascii", "backslashreplace").decode("ascii")


def lokirivi(kohde, paatos):
    tila = "SALLITTU" if paatos.sallittu else "HYLATTY"
    osoitteet = ",".join(paatos.osoitteet) or "-"
    portti = "-" if paatos.portti is None else str(paatos.portti)
    return _ascii("scope_portti: %s kohde=%s portti=%s osoitteet=%s syy=%s"
                  % (tila, kohde, portti, osoitteet, paatos.syy))


def main(argv=None):
    jasennin = argparse.ArgumentParser(prog="python3 -m punainen.scope_portti",
                                       description="Punainen-agentin kohdealueportti (oletus: kielto).")
    jasennin.add_argument("--lista", required=True, help="sallittujen lista (JSON)")
    ali = jasennin.add_subparsers(dest="komento", required=True)
    t = ali.add_parser("tarkista", help="tarkista yksi kohde")
    t.add_argument("kohde")
    try:
        # Ohje ja virheet stderr:iin, jotta stdout on vain lokirivi.
        with contextlib.redirect_stdout(sys.stderr):
            args = jasennin.parse_args(argv)
    except SystemExit:
        # Fail closed: argparse-poistuminen (virhe tai -h/--help, koodi 0) ei ole koskaan SALLITTU.
        return 1
    try:
        try:
            lista = lataa_lista(args.lista)
        except ListaVirhe as e:
            paatos = Paatos(False, "lista virheellinen: %s" % e)
        else:
            paatos = tarkista(args.kohde, lista)
        print(lokirivi(args.kohde, paatos))
        return 0 if paatos.sallittu else 2
    except Exception as e:  # noqa: BLE001 - vain tyypin nimi
        print("scope_portti: VIRHE %s" % type(e).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
