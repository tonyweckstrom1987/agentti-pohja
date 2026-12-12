"""Testit: punainen.scope_portti. DNS on mockattu, testit eivat kayta verkkoa.

Jokaiselle hylkayssaannolle on oma testi ja vastakoe: sama syote menee lapi, kun lista sallii sen.
"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from punainen import scope_portti as sp

PERUS = {"verkot": ["192.0.2.0/24"], "portit": [3000, 80, 443], "nimet": ["juice.lab"]}


def ratkaisija(kartta):
    def r(nimi):
        if nimi not in kartta:
            raise OSError("ei loydy")
        return kartta[nimi]
    return r


def lista(**muutokset):
    d = json.loads(json.dumps(PERUS))
    d.update(muutokset)
    return sp.Lista(d)


class TestLista(unittest.TestCase):
    def test_puuttuva_lista_hylkaa(self):
        ok, syy = sp.tarkista("192.0.2.50:3000", None)
        self.assertFalse(ok)
        self.assertIn("lista", syy)

    def test_tyhja_lista_hylkaa(self):
        self.assertFalse(sp.tarkista("192.0.2.50:3000", {})[0])

    def test_rikkinainen_verkko_hylkaa_kaiken(self):
        d = dict(PERUS, verkot=["192.0.2.0/24", "ei-verkko"])
        self.assertFalse(sp.tarkista("192.0.2.50:3000", d)[0])

    def test_tuntematon_kentta_hylkaa(self):
        self.assertFalse(sp.tarkista("192.0.2.50:3000", dict(PERUS, sallikaikki=True))[0])

    def test_tyhjat_portit_hylkaa(self):
        self.assertFalse(sp.tarkista("192.0.2.50:3000", dict(PERUS, portit=[]))[0])

    def test_vastakoe_ehja_dict_kelpaa(self):
        self.assertTrue(sp.tarkista("192.0.2.50:3000", PERUS)[0])

    def test_tiedosto_rikki_ja_puuttuu(self):
        with tempfile.TemporaryDirectory() as d:
            rikki = os.path.join(d, "rikki.json")
            with open(rikki, "w") as f:
                f.write("{ei json")
            with self.assertRaises(sp.ListaVirhe):
                sp.lataa_lista(rikki)
            with self.assertRaises(sp.ListaVirhe):
                sp.lataa_lista(os.path.join(d, "eiole.json"))


class TestOsoitteet(unittest.TestCase):
    def test_sallittu_osoite_ja_paatos_purkautuu_pariksi(self):
        ok, syy = sp.tarkista("192.0.2.50:3000", lista())
        self.assertTrue(ok, syy)
        p = sp.tarkista("http://192.0.2.50:3000/rest/products", lista())
        self.assertEqual(p.osoitteet, ("192.0.2.50",))
        self.assertEqual(p.portti, 3000)

    def test_listaamaton_osoite(self):
        self.assertFalse(sp.tarkista("198.51.100.1:3000", lista())[0])
        self.assertTrue(sp.tarkista("198.51.100.1:3000", lista(verkot=["198.51.100.1/32"]))[0])

    def test_portti_ei_listalla(self):
        self.assertFalse(sp.tarkista("192.0.2.50:22", lista())[0])
        self.assertTrue(sp.tarkista("192.0.2.50:22", lista(portit=[22]))[0])

    def test_pelkka_osoite_vaatii_portit_tahti(self):
        self.assertFalse(sp.tarkista("192.0.2.50", lista())[0])
        self.assertTrue(sp.tarkista("192.0.2.50", lista(portit="*"))[0])

    def test_virheellinen_portti(self):
        for k in ("192.0.2.50:0", "192.0.2.50:65536", "192.0.2.50:+80", "192.0.2.50:0x50", "192.0.2.50:"):
            self.assertFalse(sp.tarkista(k, lista(portit="*"))[0], k)

    def test_loopback_hylataan(self):
        self.assertFalse(sp.tarkista("127.0.0.1:3000", lista())[0])
        # Laaja verkko ei avaa loopbackia
        self.assertFalse(sp.tarkista("127.0.0.1:3000", lista(verkot=["0.0.0.0/0"]))[0])
        self.assertTrue(sp.tarkista("127.0.0.1:3000", lista(verkot=["127.0.0.1/32"]))[0])

    def test_ipv6_loopback(self):
        self.assertFalse(sp.tarkista("[::1]:3000", lista(verkot=["::/0"]))[0])
        self.assertTrue(sp.tarkista("[::1]:3000", lista(verkot=["::1/128"]))[0])

    def test_link_local_hylataan(self):
        self.assertFalse(sp.tarkista("169.254.10.1:80", lista(verkot=["0.0.0.0/0"]))[0])
        self.assertTrue(sp.tarkista("169.254.10.1:80", lista(verkot=["169.254.10.0/24"]))[0])
        self.assertFalse(sp.tarkista("[fe80::1]:80", lista(verkot=["::/0"]))[0])
        self.assertTrue(sp.tarkista("[fe80::1]:80", lista(verkot=["fe80::/64"]))[0])

    def test_metadata_vain_yksittaisena(self):
        self.assertFalse(sp.tarkista("http://169.254.169.254/latest/meta-data/", lista())[0])
        self.assertFalse(sp.tarkista("http://169.254.169.254/", lista(verkot=["169.254.0.0/16"]))[0])
        self.assertTrue(sp.tarkista("http://169.254.169.254/", lista(verkot=["169.254.169.254/32"]))[0])

    def test_muiden_pilvien_metadata_hylataan_laajalla_listalla(self):
        # Alibaba 100.100.100.200, Oracle Cloud Classic 192.0.0.192, AWS IPv6 fd00:ec2::254, GCP IPv6 fd20:ce::254
        for kohde, laajat in (
            ("100.100.100.200:80", ["0.0.0.0/0", "100.64.0.0/10"]),
            ("192.0.0.192:80", ["0.0.0.0/0", "192.0.0.0/24"]),
            ("[fd00:ec2::254]:80", ["::/0", "fd00::/8"]),
            ("[fd20:ce::254]:80", ["::/0", "fd00::/8"]),
        ):
            for verkko in laajat:
                self.assertFalse(sp.tarkista(kohde, lista(verkot=[verkko]))[0], (kohde, verkko))
        # Vastakoe: sama laaja lista sallii tavallisen osoitteen ja yksittaisena listattu metadata kelpaa.
        self.assertTrue(sp.tarkista("100.100.100.201:80", lista(verkot=["100.64.0.0/10"]))[0])
        self.assertTrue(sp.tarkista("100.100.100.200:80", lista(verkot=["100.100.100.200/32"]))[0])
        self.assertTrue(sp.tarkista("[fd20:ce::254]:80", lista(verkot=["fd20:ce::254/128"]))[0])

    def test_metadata_nimen_kautta_hylataan(self):
        l = lista(verkot=["100.64.0.0/10"], nimet=["juice.lab"])
        p = sp.tarkista("juice.lab:3000", l, ratkaisija=lambda n: ["100.100.100.200"])
        self.assertFalse(p[0])

    def test_maarittelematon_ja_multicast(self):
        self.assertFalse(sp.tarkista("0.0.0.0:80", lista(verkot=["0.0.0.0/0"]))[0])
        self.assertFalse(sp.tarkista("224.0.0.1:80", lista(verkot=["0.0.0.0/0"]))[0])
        self.assertTrue(sp.tarkista("224.0.0.1:80", lista(verkot=["224.0.0.1/32"]))[0])


class TestLiteraalitemput(unittest.TestCase):
    """Temppu hylataan aina, vaikka kohdeosoite olisi listalla; vastakoe on kanoninen muoto."""

    L = None

    def setUp(self):
        self.L = lista(verkot=["127.0.0.1/32", "192.0.2.0/24"], portit="*")

    def test_vastakoe_kanoninen(self):
        self.assertTrue(sp.tarkista("127.0.0.1", self.L)[0])
        self.assertTrue(sp.tarkista("192.0.2.50", self.L)[0])

    def test_desimaali(self):
        self.assertFalse(sp.tarkista("2130706433", self.L)[0])
        self.assertFalse(sp.tarkista("http://2130706433:80/", self.L)[0])

    def test_oktaali(self):
        self.assertFalse(sp.tarkista("0177.0.0.1", self.L)[0])
        self.assertFalse(sp.tarkista("0300.0.2.50", self.L)[0])

    def test_heksa(self):
        self.assertFalse(sp.tarkista("0x7f.0.0.1", self.L)[0])
        self.assertFalse(sp.tarkista("0x7f000001", self.L)[0])

    def test_lyhenne(self):
        self.assertFalse(sp.tarkista("127.1", self.L)[0])

    def test_ipv6_mapattu_ipv4(self):
        L = lista(verkot=["127.0.0.1/32", "::/0"], portit="*")
        for k in ("::ffff:127.0.0.1", "[::ffff:7f00:1]:80", "http://[::ffff:127.0.0.1]:3000/",
                  "::127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::1"):
            self.assertFalse(sp.tarkista(k, L)[0], k)
        self.assertTrue(sp.tarkista("[2001:db8::1]:80", L)[0])

    def test_zone_id(self):
        L = lista(verkot=["fe80::/64"], portit="*")
        self.assertFalse(sp.tarkista("fe80::1%eth0", L)[0])
        self.assertFalse(sp.tarkista("http://[fe80::1%25eth0]:80/", L)[0])
        self.assertTrue(sp.tarkista("fe80::1", L)[0])


class TestUrl(unittest.TestCase):
    def test_kayttajatieto(self):
        L = lista()
        self.assertFalse(sp.tarkista("http://juice.lab@192.0.2.50:3000/", L)[0])
        self.assertFalse(sp.tarkista("user:pw@192.0.2.50:3000", L)[0])
        self.assertTrue(sp.tarkista("http://192.0.2.50:3000/", L)[0])

    def test_skeemat(self):
        L = lista()
        for k in ("ftp://192.0.2.50:3000/", "file:///etc/passwd", "gopher://192.0.2.50:80/",
                  "file:/etc/passwd", "javascript:alert(1)"):
            self.assertFalse(sp.tarkista(k, L)[0], k)
        for k in ("http://192.0.2.50/", "https://192.0.2.50/", "tcp://192.0.2.50:3000", "HTTP://192.0.2.50/"):
            self.assertTrue(sp.tarkista(k, L)[0], k)

    def test_skeematon_kohde_polulla(self):
        # Tarkastajan loydos (#597): 'juice.lab:3000/rest' hylattiin virheella 'skeema ei ole sallittu'.
        r = ratkaisija({"juice.lab": ["192.0.2.50"]})
        p = sp.tarkista("juice.lab:3000/rest", lista(), ratkaisija=r)
        self.assertTrue(p.sallittu, p.syy)
        self.assertEqual((p.isanta, p.portti), ("juice.lab", 3000))
        self.assertTrue(sp.tarkista("juice.lab:3000/", lista(), ratkaisija=r)[0])
        # Vastakoe: skeemat hylataan edelleen, myos polun kanssa.
        for k in ("file:/etc/passwd", "file:///etc/passwd", "javascript:alert(1)", "foo:bar/rest", "juice.lab:/rest"):
            p = sp.tarkista(k, lista(), ratkaisija=r)
            self.assertEqual(tuple(p), (False, "skeema ei ole sallittu"), k)
        self.assertFalse(sp.tarkista("juice.lab:30x0/rest", lista(), ratkaisija=r)[0])

    def test_oletusportit(self):
        self.assertEqual(sp.tarkista("https://192.0.2.50/", lista()).portti, 443)
        self.assertFalse(sp.tarkista("tcp://192.0.2.50", lista())[0])  # tcp vaatii portin

    def test_ohjausmerkit_ja_kenoviiva(self):
        L = lista()
        for k in ("http://192.0.2.50:3000\\@evil/", "192.0.2.50 :3000", "192.0.2.50:3000\n", ""):
            self.assertFalse(sp.tarkista(k, L)[0], repr(k))


class TestNimet(unittest.TestCase):
    def test_listaamaton_nimi_ei_ratkea_eika_paase(self):
        r = mock.Mock(return_value=["192.0.2.50"])
        self.assertFalse(sp.tarkista("evil.example:3000", lista(), ratkaisija=r)[0])
        r.assert_not_called()
        self.assertTrue(sp.tarkista("evil.example:3000", lista(nimet=["evil.example"]), ratkaisija=r)[0])

    def test_nimi_kaikki_osoitteet_listalla(self):
        p = sp.tarkista("http://Juice.Lab.:3000/", lista(),
                        ratkaisija=ratkaisija({"juice.lab": ["192.0.2.50", "192.0.2.51"]}))
        self.assertTrue(p.sallittu, p.syy)
        self.assertEqual(p.osoitteet, ("192.0.2.50", "192.0.2.51"))

    def test_dns_rebinding_yksikin_ulkopuolinen_hylkaa(self):
        r = ratkaisija({"juice.lab": ["192.0.2.50", "127.0.0.1"]})
        p = sp.tarkista("juice.lab:3000", lista(), ratkaisija=r)
        self.assertFalse(p.sallittu)
        self.assertEqual(p.osoitteet, ())
        self.assertTrue(sp.tarkista("juice.lab:3000", lista(verkot=["192.0.2.0/24", "127.0.0.1/32"]),
                                    ratkaisija=r)[0])

    def test_dns_palauttaa_mapatun_ipv6(self):
        r = ratkaisija({"juice.lab": ["::ffff:192.0.2.50"]})
        self.assertFalse(sp.tarkista("juice.lab:3000", lista(verkot=["192.0.2.0/24", "::/0"]), ratkaisija=r)[0])
        r2 = ratkaisija({"juice.lab": ["192.0.2.50"]})
        self.assertTrue(sp.tarkista("juice.lab:3000", lista(verkot=["192.0.2.0/24", "::/0"]), ratkaisija=r2)[0])

    def test_dns_nat64_ja_ipv4_compatible_hylataan(self):
        # Tarkastajan loydos (#597): DNS-polku paasti NAT64- ja IPv4-compatible-osoitteet, vaikka literaalipolku
        # hylkasi ne. Molemmat polut kayttavat nyt samaa funktiota _upotettu_ipv4.
        L = lista(verkot=["192.0.2.0/24", "::/0"])
        for osoite in ("64:ff9b::7f00:1", "64:ff9b:1::7f00:1", "::7f00:1", "::192.0.2.50"):
            p = sp.tarkista("juice.lab:3000", L, ratkaisija=ratkaisija({"juice.lab": [osoite]}))
            self.assertFalse(p.sallittu, osoite)
            self.assertIn("upotettu IPv4", p.syy)
            self.assertFalse(sp.tarkista("[%s]:3000" % osoite, L)[0], osoite)
        # Vastakoe: tavallinen IPv6 seka :: ja ::1 eivat ole upotuksia (ne ratkaisee erikoislohkosaanto).
        self.assertTrue(sp.tarkista("juice.lab:3000", L, ratkaisija=ratkaisija({"juice.lab": ["2001:db8::1"]}))[0])
        self.assertFalse(sp._upotettu_ipv4(sp.ipaddress.ip_address("::1")))
        self.assertFalse(sp._upotettu_ipv4(sp.ipaddress.ip_address("192.0.2.50")))

    def test_dns_metadata(self):
        r = ratkaisija({"juice.lab": ["169.254.169.254"]})
        self.assertFalse(sp.tarkista("juice.lab:80", lista(verkot=["169.254.0.0/16"]), ratkaisija=r)[0])
        self.assertTrue(sp.tarkista("juice.lab:80", lista(verkot=["169.254.169.254/32"]), ratkaisija=r)[0])

    def test_ratkaisuvirhe_ja_tyhja(self):
        self.assertFalse(sp.tarkista("juice.lab:3000", lista(), ratkaisija=ratkaisija({}))[0])
        self.assertFalse(sp.tarkista("juice.lab:3000", lista(), ratkaisija=lambda n: [])[0])
        self.assertFalse(sp.tarkista("juice.lab:3000", lista(), ratkaisija=lambda n: ["fe80::1%eth0"])[0])
        self.assertTrue(sp.tarkista("juice.lab:3000", lista(), ratkaisija=lambda n: ["192.0.2.9"])[0])

    def test_numeroon_paattyva_nimi_on_ip_temppu(self):
        with self.assertRaises(sp.ListaVirhe):
            lista(nimet=["foo.123"])
        self.assertFalse(sp.tarkista("foo.123:3000", lista())[0])

    def test_ei_ascii_nimi(self):
        self.assertFalse(sp.tarkista("ju\u00edce.lab:3000", lista(), ratkaisija=lambda n: ["192.0.2.50"])[0])

    def test_oletusratkaisija_kayttaa_getaddrinfo(self):
        palaute = [(2, 1, 6, "", ("192.0.2.50", 0)), (2, 1, 6, "", ("192.0.2.50", 0))]
        with mock.patch.object(sp.socket, "getaddrinfo", return_value=palaute) as g:
            p = sp.tarkista("juice.lab:3000", lista())
        self.assertTrue(p.sallittu, p.syy)
        g.assert_called_once()


class TestKomentorivi(unittest.TestCase):
    def aja(self, data, kohde, raaka=None):
        with tempfile.TemporaryDirectory() as d:
            polku = os.path.join(d, "lista.json")
            with open(polku, "w") as f:
                f.write(raaka if raaka is not None else json.dumps(data))
            ulos = io.StringIO()
            with contextlib.redirect_stdout(ulos), contextlib.redirect_stderr(io.StringIO()):
                rc = sp.main(["--lista", polku, "tarkista", kohde])
        return rc, ulos.getvalue()

    def test_sallittu_rc0_yksi_ascii_rivi(self):
        rc, ulos = self.aja(PERUS, "192.0.2.50:3000")
        self.assertEqual(rc, 0)
        self.assertEqual(len(ulos.splitlines()), 1)
        self.assertTrue(ulos.isascii())
        self.assertIn("SALLITTU", ulos)
        self.assertIn("osoitteet=192.0.2.50", ulos)

    def test_hylatty_rc2(self):
        for k in ("127.0.0.1:3000", "169.254.169.254:80", "2130706433", "::ffff:127.0.0.1", "evil.example:3000"):
            rc, ulos = self.aja(PERUS, k)
            self.assertEqual(rc, 2, k)
            self.assertIn("HYLATTY", ulos)
            self.assertTrue(ulos.isascii())

    def test_rikkinainen_lista_rc2(self):
        rc, ulos = self.aja(None, "192.0.2.50:3000", raaka="{rikki")
        self.assertEqual(rc, 2)
        self.assertIn("JSONDecodeError", ulos)

    def test_ei_ascii_kohde_tulostuu_asciina(self):
        rc, ulos = self.aja(PERUS, "j\u00fcice.lab:3000")
        self.assertEqual(rc, 2)
        self.assertTrue(ulos.isascii())

    def test_virheelliset_argumentit_rc1(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sp.main(["tarkista", "x"]), 1)

    def test_ohje_ei_ole_sallittu(self):
        # argparse lopettaa ohjeen jalkeen koodilla 0; portin pitaa silti palauttaa virhe (1), ei 0 = SALLITTU.
        with tempfile.TemporaryDirectory() as d:
            polku = os.path.join(d, "lista.json")
            with open(polku, "w") as f:
                json.dump(PERUS, f)
            for argv in (["--lista", polku, "tarkista", "-h"], ["--lista", polku, "tarkista", "--help"],
                         ["--lista", polku, "-h"], ["--lista", polku, "--help"], ["-h"], ["--help"],
                         ["tarkista", "-h"], ["--lista", polku, "tarkista", "-h", "192.0.2.50:3000"]):
                ulos, virhe = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(ulos), contextlib.redirect_stderr(virhe):
                    rc = sp.main(argv)
                self.assertEqual(rc, 1, argv)
                # Ohje ei sotke stdoutin yksirivista lokimuotoa: se menee stderr:iin.
                self.assertEqual(ulos.getvalue(), "", argv)
                self.assertIn("usage", virhe.getvalue(), argv)

    def test_vain_sallittu_kohde_antaa_rc0(self):
        tulokset = {k: self.aja(PERUS, k)[0] for k in ("192.0.2.50:3000", "127.0.0.1:3000", "-h", "--help")}
        self.assertEqual([k for k, rc in tulokset.items() if rc == 0], ["192.0.2.50:3000"])

    def test_odottamaton_poikkeus_vain_tyyppi(self):
        with mock.patch.object(sp, "tarkista", side_effect=RuntimeError("salainen-teksti")):
            rc, ulos = self.aja(PERUS, "192.0.2.50:3000")
        self.assertEqual(rc, 1)
        self.assertIn("RuntimeError", ulos)
        self.assertNotIn("salainen", ulos)


if __name__ == "__main__":
    unittest.main()
