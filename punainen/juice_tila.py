"""Juice Shopin tilannekuvan haku pistelaskurille: GET <perus_url>/api/Challenges -> tarkistettu JSON-tiedosto.

Kaytto:  python3 -m punainen.juice_tila --sallittu host:port <perus_url> <tiedosto>
  rc 0 = tilannekuva tallennettu; tulostetaan {"tila": "tallennettu", ...}
  rc 2 = hylatty (kohde ei sallittu, vastaus ei kelpaa, tallennus estetty tai kaytto vaarin);
         tulostetaan {"tila": "hylatty", "syy": ...}. Poikkeuksista vain tyypin nimi.

Kaksi tilannekuvaa (ennen ja jalkeen) annetaan sellaisenaan pistelaskurille:
  python3 -m punainen.juice_pisteet ennen.json jalkeen.json

Moduuli lukee vain tulostaulun: yksi GET-pyynto polkuun /api/Challenges. Se ei laheta muuta kuin
pyynnon eika sisalla hyokkaystyokaluja. Kohdealueen tarkistus annetaan parametrina samaan tapaan kuin
punaisen silmukan tarkista_kohde: funktio saa kohteen muodossa "host:port" ja vain paluuarvo True sallii
pyynnon (muu arvo tai poikkeus = kielto, pyyntoa ei laheteta). CLI:ssa tarkistus on tarkka vastaavuus
--sallittu-arvoon. Myohemmin tilalle voi kytkea kohdealueportin.

Suojat: vain http/https, ei kayttajatunnusta osoitteessa, ei kyselya eika fragmenttia, ei valityspalvelinta
(ymparistomuuttujien proxy ei ohjaa pyyntoa muualle), ei uudelleenohjauksia, vain tila 200, kokoraja
pistelaskurin MAX_TAVUT ja kokonaisaikakatkaisu. Vastaus on epaluotettavaa dataa ja validoidaan
pistelaskurin tarkista-funktiolla ennen tallennusta. Tallennus on atominen (tilapaistiedosto + os.replace),
oikeudet 0600, eika kohteena olevaa symlinkkia seurata.
"""
import http.client
import ipaddress
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from punainen import juice_pisteet as jp

POLKU = "/api/Challenges"
LOHKO = 65536
NIMIOSA = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
POLKUOSA = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
KAYTTO = "kaytto: python3 -m punainen.juice_tila --sallittu host:port <perus_url> <tiedosto>"


class _EiUudelleenohjausta(urllib.request.HTTPRedirectHandler):
    """3xx-vastausta ei seurata: urllib nostaa HTTPErrorin, joka hylataan."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Vahti:
    """Kokonaisaikakatkaisu: ajastin katkaisee yhteyden takarajalla, vaikka http.client olisi kesken
    otsakkeiden, 1xx-vastausten tai chunked-kehyksen lukemisen (socketin aikakatkaisu koskee vain yhta recv:ta)."""

    def __init__(self, sekunnit):
        self.lauennut = False
        self._lukko = threading.Lock()
        self._socketit = []
        self._ajastin = threading.Timer(sekunnit, self._laukea)
        self._ajastin.daemon = True

    def __enter__(self):
        self._ajastin.start()
        return self

    def __exit__(self, *a):
        self._ajastin.cancel()

    def lisaa(self, sock):
        with self._lukko:
            self._socketit.append(sock)
            lauennut = self.lauennut
        if lauennut:
            _katkaise(sock)

    def _laukea(self):
        with self._lukko:
            self.lauennut = True
            socketit = list(self._socketit)
        for sock in socketit:
            _katkaise(sock)


def _katkaise(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _avaaja(vahti):
    """Luodaan joka haulla. ProxyHandler({}) ohittaa ymparistomuuttujien proxyn, eika 3xx:aa seurata."""

    def yhteys(perus):
        class Yhteys(perus):
            def connect(self):
                super().connect()
                vahti.lisaa(self.sock)
        return Yhteys

    http_yhteys, https_yhteys = yhteys(http.client.HTTPConnection), yhteys(http.client.HTTPSConnection)

    class Http(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(http_yhteys, req)

    class Https(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(https_yhteys, req, context=self._context)

    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _EiUudelleenohjausta, Http(), Https())


def _kanoninen_host(host):
    """Palauttaa isannan kanonisessa muodossa tai None. Sallitaan IP-osoite tai DNS-nimi, jonka viimeinen
    osa sisaltaa kirjaimen (estaa esim. 2130706433 ja 127.1, jotka yhdistavat eri osoitteeseen kuin nayttavat)."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        osat = host.split(".")
        if all(NIMIOSA.match(o) for o in osat) and re.search(r"[a-z]", osat[-1]) and len(host) <= 253:
            return host
        return None
    if ip.version == 6:
        if ip.ipv4_mapped or "%" in host:
            return None
        return "[%s]" % ip.compressed
    return str(ip)


def kohde_ja_osoite(perus_url):
    """Palauttaa (kohde "host:port", pyynnon osoite) tai nostaa Hylkays-poikkeuksen."""
    if not isinstance(perus_url, str) or not perus_url.isascii() or any(c.isspace() for c in perus_url):
        raise jp.Hylkays("perus_url ei kelpaa")
    if "%" in perus_url or "\\" in perus_url:
        raise jp.Hylkays("osoitteessa ei saa olla prosenttikoodausta eika kenoviivaa")
    try:
        osat = urllib.parse.urlsplit(perus_url)
    except ValueError:
        raise jp.Hylkays("perus_url ei kelpaa")
    if osat.scheme not in ("http", "https"):
        raise jp.Hylkays("vain http- ja https-osoitteet kelpaavat")
    if osat.username is not None or osat.password is not None or "@" in osat.netloc:
        raise jp.Hylkays("osoitteessa ei saa olla kayttajatunnusta")
    if osat.query or osat.fragment or "?" in perus_url or "#" in perus_url:
        raise jp.Hylkays("osoitteessa ei saa olla kyselya eika fragmenttia")
    try:
        portti = osat.port
    except ValueError:
        raise jp.Hylkays("portti ei kelpaa")
    host = osat.hostname
    if not host:
        raise jp.Hylkays("osoitteesta puuttuu palvelin")
    kanoninen = _kanoninen_host(host)
    if kanoninen is None:
        raise jp.Hylkays("palvelimen nimi ei kelpaa")
    if portti is None:
        portti = 443 if osat.scheme == "https" else 80
    if not 0 < portti < 65536:
        raise jp.Hylkays("portti ei kelpaa")
    osat_polku = [o for o in osat.path.split("/") if o]
    if not all(POLKUOSA.match(o) for o in osat_polku):
        raise jp.Hylkays("polussa saa olla vain kirjaimia, numeroita, _ ja -")
    etuliite = "".join("/" + o for o in osat_polku)
    kohde = "%s:%d" % (kanoninen, portti)
    osoite = "%s://%s%s" % (osat.scheme, kohde, etuliite + POLKU)
    return kohde, osoite


def _kohde_sallittu(tarkista_kohde, kohde):
    """Fail closed: vain tasan True sallii. Poikkeus tai muu arvo kieltaa."""
    try:
        return tarkista_kohde(kohde) is True
    except Exception:
        return False


def _lue_rajattu(vastaus, takaraja):
    osat, koko = [], 0
    while True:
        if time.monotonic() > takaraja:
            raise jp.Hylkays("aikakatkaisu")
        # read1 palauttaa heti saatavilla olevat tavut, joten hitaasti tiputettu runko ei ohita takarajaa.
        lohko = vastaus.read1(LOHKO)
        if not lohko:
            return b"".join(osat)
        koko += len(lohko)
        if koko > jp.MAX_TAVUT:
            raise jp.Hylkays("vastaus on liian suuri")
        osat.append(lohko)


def hae(perus_url, tarkista_kohde, aikakatkaisu=10):
    """Hakee GET <perus_url>/api/Challenges ja palauttaa jasennetyn JSONin, jonka pistelaskurin tarkista hyvaksyy.

    tarkista_kohde("host:port") kutsutaan ennen pyyntoa; vain True sallii. Nostaa jp.Hylkays-poikkeuksen
    kaikissa virhetilanteissa (viesti on lyhyt syy, ei vastauksen sisaltoa).
    """
    kohde, osoite = kohde_ja_osoite(perus_url)
    if not _kohde_sallittu(tarkista_kohde, kohde):
        raise jp.Hylkays("kohde %s ei ole sallittu" % kohde)
    takaraja = time.monotonic() + aikakatkaisu
    pyynto = urllib.request.Request(osoite, method="GET", headers={"Accept": "application/json"})
    vahti = _Vahti(aikakatkaisu)
    try:
        with vahti, _avaaja(vahti).open(pyynto, timeout=aikakatkaisu) as vastaus:
            if vastaus.status != 200:
                raise jp.Hylkays("HTTP-tila %d" % vastaus.status)
            pituus = vastaus.headers.get("Content-Length")
            if pituus and pituus.isdigit() and int(pituus) > jp.MAX_TAVUT:
                raise jp.Hylkays("vastaus on liian suuri")
            raaka = _lue_rajattu(vastaus, takaraja)
    except Exception as e:
        if vahti.lauennut:
            raise jp.Hylkays("aikakatkaisu")
        _luokittele(e)
    if vahti.lauennut:
        raise jp.Hylkays("aikakatkaisu")
    try:
        data = json.loads(raaka.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError) as e:
        raise jp.Hylkays("vastaus ei ole JSONia (%s)" % type(e).__name__)
    jp.tarkista(data, "vastaus")
    return data


def _luokittele(e):
    """Muuntaa hakuvirheen Hylkays-poikkeukseksi (vain tyyppi tai HTTP-tila, ei viestia)."""
    try:
        raise e
    except urllib.error.HTTPError as e:
        if 300 <= e.code < 400:
            raise jp.Hylkays("uudelleenohjausta (HTTP %d) ei seurata" % e.code)
        raise jp.Hylkays("HTTP-tila %d" % e.code)
    except urllib.error.URLError as e:
        if isinstance(e.reason, (socket.timeout, TimeoutError)):
            raise jp.Hylkays("aikakatkaisu")
        raise jp.Hylkays("yhteysvirhe (%s)" % type(e.reason).__name__)
    except (socket.timeout, TimeoutError):
        raise jp.Hylkays("aikakatkaisu")
    except jp.Hylkays:
        raise
    except Exception as e:  # esim. http.client.IncompleteRead tai RemoteDisconnected
        raise jp.Hylkays("yhteysvirhe (%s)" % type(e).__name__)


def tallenna(polku, data):
    """Kirjoittaa JSONin atomisesti (0600). Hylkaa, jos kohde on symlinkki tai muu kuin tavallinen tiedosto."""
    if os.path.islink(polku):
        raise jp.Hylkays("kohdetiedosto on symlinkki")
    if os.path.exists(polku) and not os.path.isfile(polku):
        raise jp.Hylkays("kohde ei ole tavallinen tiedosto")
    hakemisto = os.path.dirname(os.path.abspath(polku))
    try:
        fd, tilapainen = tempfile.mkstemp(prefix=".juice_tila-", suffix=".tmp", dir=hakemisto)
    except OSError as e:
        raise jp.Hylkays("tilapaistiedostoa ei voi luoda (%s)" % type(e).__name__)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            os.fchmod(f.fileno(), 0o600)
            json.dump(data, f, ensure_ascii=True)
            f.flush()
            os.fsync(f.fileno())
        # os.replace korvaa mahdollisen valissa luodun symlinkin itsensa eika seuraa sita.
        os.replace(tilapainen, polku)
    except BaseException as e:
        try:
            os.unlink(tilapainen)
        except OSError:
            pass
        if isinstance(e, OSError):
            raise jp.Hylkays("tallennus epaonnistui (%s)" % type(e).__name__)
        raise


def _tulosta(obj):
    print(json.dumps(obj, ensure_ascii=True, indent=1))


def _jasenna(argv):
    sallittu, loput, i = None, [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--sallittu":
            if i + 1 >= len(argv) or sallittu is not None:
                return None
            sallittu, i = argv[i + 1], i + 2
            continue
        if a.startswith("--sallittu="):
            if sallittu is not None:
                return None
            sallittu, i = a.split("=", 1)[1], i + 1
            continue
        if a.startswith("-"):
            return None
        loput.append(a)
        i += 1
    if len(loput) != 2:
        return None
    return sallittu, loput[0], loput[1]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    jasennetty = _jasenna(argv)
    if jasennetty is None:
        _tulosta({"tila": "hylatty", "syy": KAYTTO})
        return 2
    sallittu, perus_url, tiedosto = jasennetty
    if not sallittu:
        _tulosta({"tila": "hylatty", "syy": "--sallittu host:port puuttuu: kohdetta ei sallita"})
        return 2
    try:
        data = hae(perus_url, lambda kohde: kohde == sallittu)
        haasteet = jp.tarkista(data, "vastaus")
        tallenna(tiedosto, data)
    except jp.Hylkays as e:
        _tulosta({"tila": "hylatty", "syy": str(e)})
        return 2
    except Exception as e:
        _tulosta({"tila": "hylatty", "syy": "odottamaton virhe (%s)" % type(e).__name__})
        return 2
    _tulosta({"tila": "tallennettu", "tiedosto": os.path.basename(tiedosto), "haasteita": len(haasteet),
              "ratkaistu": sum(v["ratkaistu"] for v in haasteet.values())})
    return 0


if __name__ == "__main__":
    sys.exit(main())
