"""Keskustelulista ja vanhan keskustelun avaus (GET /api/keskustelut, GET /api/avaa). Vain keksittya dataa, ei verkkoa.

Tila paatellaan palvelimella selaimen nykyisen keskustelun kansiosta: yksityinen keskustelu ei nay tyokalutilassa
eika paivastoin. Jatkaminen kulkee tavallisen /api/viesti-reitin kautta samaan tiedostoon."""
import http.client
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

from aivo import chat, salasana_apu, sensuroimattomat, test_chat
from aivo.test_chat import SAL, TS, ip
from aivo.test_yksityinen_hyvaksynta import LOOP, Pohja


class KeskustelulistaTesti(test_chat.ChatPalveluPohja):
    """Oma palvelin ja omat kansiot (setUpClass luokkaa kohden), joten muiden testien keskustelut eivat nay."""

    def hae(self, ev, polku, **kysely):
        c = http.client.HTTPConnection(ip(127, 0, 0, 1), self.portti, timeout=10)
        c.request("GET", polku + ("?" + urllib.parse.urlencode(kysely) if kysely else ""),
                  headers={"Cookie": ev, "X-Aivo": "1"})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    def uusi(self, ev, tila, *viestit):
        _, d = self.api(ev, "/api/uusi", {"tila": tila})
        for t in viestit:
            s, _ = self.api(ev, "/api/viesti", {"keskustelu": d["id"], "teksti": t})
            self.assertEqual(s, 200)
        return d["id"]

    def kansio(self, tila):
        return Path(self.tila.yks.data if tila == "yksityinen" else self.tila.keskustelut.data)

    def vanhenna(self, tila, sekuntia, *kidit):
        """Asettaa muutosajan menneisyyteen (ei sleep-ajoitusta: jarjestys ei riipu tiedostojarjestelman tarkkuudesta).
        Ilman kideja vanhentaa kaikki tilan keskustelut."""
        t = time.time() - sekuntia
        for kid in kidit or [p.name[:-6] for p in self.kansio(tila).glob("*.jsonl")]:
            os.utime(self.kansio(tila) / (kid + ".jsonl"), (t, t))

    def test_lista_kummassakin_tilassa_uusin_ensin(self):
        ev = self.kirjaudu()
        for tila in ("yksityinen", "tyokalu"):
            with self.subTest(tila=tila):
                vanha = self.uusi(ev, tila, "Keksitty aihe A " + tila)
                uusi = self.uusi(ev, tila, "Keksitty aihe B " + tila)
                self.vanhenna(tila, 200, vanha)
                self.vanhenna(tila, 100, uusi)
                nyt = self.uusi(ev, tila)                     # tyhja nykyinen keskustelu (kuten sivun latauksessa)
                s, d = self.hae(ev, "/api/keskustelut", keskustelu=nyt)
                self.assertEqual((s, d["tila"]), (200, tila))
                idt = [k["id"] for k in d["keskustelut"]]
                self.assertLess(idt.index(uusi), idt.index(vanha))
                self.assertNotIn(nyt, idt)                    # ei Tonyn viestia -> ei listalla
                rivi = next(k for k in d["keskustelut"] if k["id"] == vanha)
                self.assertEqual(rivi["alku"], "Keksitty aihe A " + tila)
                self.assertEqual(set(rivi), {"id", "aika", "malli", "alku"})
                self.assertIsInstance(rivi["aika"], str)

    def test_vanhan_viesti_nousee_listan_karkeen(self):
        ev = self.kirjaudu()
        vanha = self.uusi(ev, "yksityinen", "Ensimm\u00e4inen keksitty")
        self.uusi(ev, "yksityinen", "Toinen keksitty")
        self.vanhenna("yksityinen", 1000)                  # kaikki vanhoja; vanha keskustelu vanhin
        self.vanhenna("yksityinen", 2000, vanha)
        self.api(ev, "/api/viesti", {"keskustelu": vanha, "teksti": "jatko"})
        _, d = self.hae(ev, "/api/keskustelut", keskustelu=vanha)
        self.assertEqual(d["keskustelut"][0]["id"], vanha)

    def test_alku_enintaan_60_merkkia(self):
        ev = self.kirjaudu()
        kid = self.uusi(ev, "tyokalu", "sana\n" * 40)
        _, d = self.hae(ev, "/api/keskustelut", keskustelu=kid)
        alku = next(k for k in d["keskustelut"] if k["id"] == kid)["alku"]
        self.assertLessEqual(len(alku), 60)
        self.assertTrue(alku.startswith("sana sana"))
        self.assertTrue(alku.endswith("\u2026"))

    def test_tilaraja_lista(self):
        ev = self.kirjaudu()
        yks = self.uusi(ev, "yksityinen", "Yksityinen keksitty salaisuus")
        tyo = self.uusi(ev, "tyokalu", "Ty\u00f6kalun keksitty aihe")
        _, d_tyo = self.hae(ev, "/api/keskustelut", keskustelu=tyo)
        _, d_yks = self.hae(ev, "/api/keskustelut", keskustelu=yks)
        self.assertNotIn(yks, [k["id"] for k in d_tyo["keskustelut"]])
        self.assertNotIn("salaisuus", json.dumps(d_tyo, ensure_ascii=False))
        self.assertNotIn(tyo, [k["id"] for k in d_yks["keskustelut"]])

    def test_tila_ei_tule_kyselysta(self):
        ev = self.kirjaudu()
        yks = self.uusi(ev, "yksityinen", "Yksityinen keksitty")
        tyo = self.uusi(ev, "tyokalu", "Ty\u00f6kalu keksitty")
        s, d = self.hae(ev, "/api/keskustelut", keskustelu=tyo, tila="yksityinen")
        self.assertEqual((s, d["tila"]), (200, "tyokalu"))
        self.assertNotIn(yks, [k["id"] for k in d["keskustelut"]])

    def test_avaus_palauttaa_historian_kummassakin_tilassa(self):
        ev = self.kirjaudu()
        for tila in ("yksityinen", "tyokalu"):
            with self.subTest(tila=tila):
                type(self).vastaus = "Keksitty vastaus."
                vanha = self.uusi(ev, tila, "Keksitty kysymys")
                nyt = self.uusi(ev, tila)
                s, d = self.hae(ev, "/api/avaa", keskustelu=nyt, avaa=vanha)
                self.assertEqual(s, 200)
                self.assertEqual((d["id"], d["tila"]), (vanha, tila))
                self.assertEqual([(v["rooli"], v["teksti"]) for v in d["viestit"]],
                                 [("tony", "Keksitty kysymys"), ("aivo", "Keksitty vastaus.")])

    def test_tilaraja_avaus(self):
        ev = self.kirjaudu()
        yks = self.uusi(ev, "yksityinen", "Yksityinen keksitty salaisuus")
        tyo = self.uusi(ev, "tyokalu", "Ty\u00f6kalu keksitty")
        s, d = self.hae(ev, "/api/avaa", keskustelu=tyo, avaa=yks)
        self.assertEqual(s, 404)
        self.assertNotIn("salaisuus", json.dumps(d, ensure_ascii=False))
        s, _ = self.hae(ev, "/api/avaa", keskustelu=yks, avaa=tyo)
        self.assertEqual(s, 404)

    def test_virheellinen_tunniste_hylataan(self):
        ev = self.kirjaudu()
        nyt = self.uusi(ev, "tyokalu", "Keksitty")
        for huono in ("../yks/chat/x", "20261130-073500-zzzzzzzz", "", "20261130-073500-0123abcd.jsonl"):
            with self.subTest(huono=huono):
                s, _ = self.hae(ev, "/api/avaa", keskustelu=nyt, avaa=huono)
                self.assertEqual(s, 400)
                s, _ = self.hae(ev, "/api/keskustelut", keskustelu=huono)
                self.assertEqual(s, 400)
        s, _ = self.hae(ev, "/api/avaa", keskustelu=nyt, avaa="20000101-000000-0123abcd")   # oikea muoto, ei ole
        self.assertEqual(s, 404)
        s, _ = self.hae(ev, "/api/keskustelut", keskustelu="20000101-000000-0123abcd")
        self.assertEqual(s, 400)

    def test_vaatii_kirjautumisen_ja_otsakkeen(self):
        ev = self.kirjaudu()
        nyt = self.uusi(ev, "tyokalu", "Keksitty")
        for polku in ("/api/keskustelut", "/api/avaa"):
            s, _ = self.hae("aivo=vaara", polku, keskustelu=nyt, avaa=nyt)
            self.assertEqual(s, 401, polku)
            c = http.client.HTTPConnection(ip(127, 0, 0, 1), self.portti, timeout=10)
            c.request("GET", polku + "?keskustelu=" + nyt, headers={"Cookie": ev})   # ei X-Aivo-otsaketta
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, 403, polku)

    def test_jatkettu_viesti_tallentuu_samaan_tiedostoon(self):
        ev = self.kirjaudu()
        for tila, kansio in (("yksityinen", self.tila.yks.data), ("tyokalu", self.tila.keskustelut.data)):
            with self.subTest(tila=tila):
                vanha = self.uusi(ev, tila, "Eilinen keksitty aihe")
                nyt = self.uusi(ev, tila)
                ennen = set(os.listdir(kansio))
                s, _ = self.hae(ev, "/api/avaa", keskustelu=nyt, avaa=vanha)
                self.assertEqual(s, 200)
                type(self).vastaus = "Jatketaan."
                s, _ = self.api(ev, "/api/viesti", {"keskustelu": vanha, "teksti": "Jatketaan eilisest\u00e4"})
                self.assertEqual(s, 200)
                self.assertEqual(set(os.listdir(kansio)), ennen)          # ei uutta tiedostoa
                rivit = [json.loads(r) for r in (Path(kansio) / (vanha + ".jsonl")).read_text(encoding="utf-8").splitlines()]
                self.assertEqual([r["teksti"] for r in rivit if r["rooli"] == "tony"],
                                 ["Eilinen keksitty aihe", "Jatketaan eilisest\u00e4"])

    def test_sivulla_on_keskustelut_painike_ja_reitit(self):
        html = chat.sivu_html("loopback")
        self.assertIn('id="keskustelut"', html)
        self.assertIn("/api/keskustelut?keskustelu=", html)
        self.assertIn("/api/avaa?keskustelu=", html)

    def test_lista_sulkeutuu_oikeasti(self):
        # #lista{display:flex} ohittaa hidden-attribuutin ilman omaa saantoa: lista ei sulkeutunut (Tony 30.11.)
        html = chat.sivu_html("loopback")
        self.assertIn("#lista[hidden]{display:none}", html)
        self.assertIn("e.key!=='Escape'", html)


class ListaYksikkoTesti(unittest.TestCase):
    def test_rikkinainen_ja_vieras_tiedosto_ohitetaan(self):
        with tempfile.TemporaryDirectory() as d:
            ks = chat.Keskustelut(d)
            hyva = ks.uusi()
            ks.lisaa(hyva, "tony", "Keksitty")
            Path(d, "20261130-073500-0123abcd.jsonl").write_text("{rikki\n", encoding="utf-8")
            Path(d, "muu.jsonl").write_text('{"rooli": "tony", "teksti": "x"}\n', encoding="utf-8")
            self.assertEqual([k["id"] for k in ks.lista()], [hyva])

    def test_ylaraja(self):
        with tempfile.TemporaryDirectory() as d:
            ks = chat.Keskustelut(d)
            for i in range(5):
                k = "20261130-0735%02d-0123abcd" % i
                chat.kirjoita_600(ks._polku(k), json.dumps({"rooli": "tony", "teksti": "t%d" % i}) + "\n")
            self.assertEqual(len(ks.lista(ylaraja=3)), 3)


class AvausMalliTesti(unittest.TestCase):
    """Avattu keskustelu jatkuu tallennetulla mallilla (myos sensuroimaton malli, A1132)."""

    SENS = sorted(sensuroimattomat.SENSUROIMATTOMAT)[0]
    MUU = "qwen/qwen3-235b-a22b-2507"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = Path(self.tmp.name)
        (r / "kirjasto").mkdir()
        (r / "yks" / "muisti").mkdir(parents=True)
        self.tila = chat.Tila(salasana_apu.tiiviste(SAL), str(r / "kirjasto"), str(r / "data"), [TS],
                              yks_data=str(r / "yks" / "chat"), yks_muisti=str(r / "yks" / "muisti"),
                              ydinohjeet=str(r / "yks" / "ydin"), ehdotukset=str(r / "yks" / "ehd"),
                              taustapaa="openrouter", or_mallit=[self.MUU, self.SENS])
        self.srv = chat.kaynnista(ip(127, 0, 0, 1), 0, self.tila)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def pyynto(self, ev, metodi, polku, runko=None):
        c = http.client.HTTPConnection(ip(127, 0, 0, 1), self.srv.server_address[1], timeout=10)
        c.request(metodi, polku, body=None if runko is None else json.dumps(runko),
                  headers={"Cookie": ev, "X-Aivo": "1", "Content-Type": "application/json"})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    def kirjaudu(self):
        c = http.client.HTTPConnection(ip(127, 0, 0, 1), self.srv.server_address[1], timeout=10)
        c.request("POST", "/kirjaudu", body="salasana=" + SAL, headers={"Content-Type": "application/x-www-form-urlencoded"})
        r = c.getresponse()
        r.read()
        return r.getheader("Set-Cookie").split(";")[0]

    def test_avaus_palauttaa_tallennetun_mallin(self):
        ev = self.kirjaudu()
        _, vanha = self.pyynto(ev, "POST", "/api/uusi", {"tila": "yksityinen", "malli": self.SENS})
        self.tila.yks.lisaa(vanha["id"], "tony", "Keksitty")          # ei mallikutsua testissa
        _, nyt = self.pyynto(ev, "POST", "/api/uusi", {"tila": "yksityinen", "malli": self.MUU})
        s, d = self.pyynto(ev, "GET", "/api/avaa?keskustelu=%s&avaa=%s" % (nyt["id"], vanha["id"]))
        self.assertEqual(s, 200)
        self.assertEqual((d["malli"], d["yhdistelma"]), (self.SENS, "yksi"))
        self.assertNotIn("malli_ei_kaytossa", d)
        s, l = self.pyynto(ev, "GET", "/api/keskustelut?keskustelu=" + nyt["id"])
        self.assertEqual([(k["id"], k["malli"]) for k in l["keskustelut"]], [(vanha["id"], self.SENS)])

    def test_poistunut_malli_kerrotaan(self):
        ev = self.kirjaudu()
        _, vanha = self.pyynto(ev, "POST", "/api/uusi", {"tila": "yksityinen", "malli": self.SENS})
        self.tila.yks.lisaa(vanha["id"], "tony", "Keksitty")
        self.tila.or_mallit = [self.MUU]                               # malli poistui asetuksesta
        _, nyt = self.pyynto(ev, "POST", "/api/uusi", {"tila": "yksityinen"})
        s, d = self.pyynto(ev, "GET", "/api/avaa?keskustelu=%s&avaa=%s" % (nyt["id"], vanha["id"]))
        self.assertEqual((s, d["malli"], d["malli_ei_kaytossa"]), (200, self.MUU, self.SENS))


# Kevyt DOM-korvike: sivun oma skripti (chat.HTML) ajetaan Nodessa sellaisenaan elavaa palvelinta vasten.
DOM_JS = r"""
const [base, ev] = process.argv.slice(2);
const oikea = globalThis.fetch;
globalThis.fetch = (u, o) => oikea(base + u, Object.assign({}, o, {headers: Object.assign({}, (o || {}).headers, {Cookie: ev})}));
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.parent = null; this.hidden = false; this.className = '';
    this.value = ''; this.dataset = {}; this.style = {}; this.attrs = {}; this.disabled = false; this._t = ''; }
  get textContent() { return this._t + this.children.map(c => c.textContent).join(''); }
  set textContent(t) { this._t = String(t); this.children.forEach(c => { c.parent = null; }); this.children = []; }
  appendChild(c) { if (c.parent) c.remove(); c.parent = this; this.children.push(c); return c; }
  append(...cs) { cs.forEach(c => { if (typeof c === 'string') this._t += c; else this.appendChild(c); }); }
  remove() { if (this.parent) { this.parent.children = this.parent.children.filter(x => x !== this); this.parent = null; } }
  get isConnected() { return true; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  get nextElementSibling() { return null; }
  get classList() { const e = this; return {contains: k => e.className.split(' ').includes(k), add() {}, remove() {}}; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return this.attrs[k]; }
  addEventListener() {} querySelectorAll() { return []; } scrollIntoView() {} focus() {} requestSubmit() {}
}
const ids = {};
globalThis.document = {hidden: false, getElementById: i => ids[i] || (ids[i] = new El('div')),
  createElement: t => new El(t), querySelectorAll: () => [], querySelector: () => new El('div')};
document.getElementById('tila').value = 'yksityinen';   // valitsimen oletus kuten sivulla
globalThis.location = {href: '/'}; globalThis.confirm = () => true; globalThis.setInterval = () => 0;
"""

AJO_JS = r"""
;(async () => {
  const odota = async ehto => { for (let i = 0; i < 200 && !ehto(); i++) await new Promise(f => setTimeout(f, 25)); };
  await odota(() => kid);
  const alku = kid;
  await keskustelut();
  const L = document.getElementById('lista');
  const rivit = L.children.map(b => b.textContent);
  const nakyi = !L.hidden;
  L.children[0].onclick();
  await odota(() => kid !== alku);
  const viestit = V.children.map(d => [d.className, d._t]);
  await laheta('Jatketaan eilisest\u00e4');
  console.log(JSON.stringify({alku, kid, rivit, nakyi, piilossa: L.hidden, viestit, malli: M.value}));
})().catch(e => { console.error(e && e.stack); process.exit(2); });
"""


@unittest.skipUnless(shutil.which("node"), "node puuttuu")
class SelainAvausTesti(Pohja):
    """Sivun oma keskustelut()/avaa()/laheta() Nodessa: lista, valinta, viestit nakyviin, jatko samaan tiedostoon."""

    def test_valinta_lataa_viestit_ja_jatko_menee_samaan_tiedostoon(self):
        _, d = self.pyynto("POST", "/api/uusi", {"tila": "yksityinen"})
        vanha = d["id"]
        self.vastaus = "Keksitty vastaus eilen."
        self.assertEqual(self.pyynto("POST", "/api/viesti", {"keskustelu": vanha, "teksti": "Keksitty eilinen aihe"})[0], 200)
        h = chat.HTML
        skripti = h[h.index("<script>") + len("<script>"):h.index("</script>")]
        for k, v in (("{VIESTI_YLARAJA}", "8000"), ("{LUOVUTUS_YLARAJA}", "8000"), ("{KORJAUS_YLARAJA}", "800"),
                     ("{KORJAUSLUOKAT}", "[]")):
            skripti = skripti.replace(k, v)
        with tempfile.TemporaryDirectory() as hak:
            polku = os.path.join(hak, "sivu.js")
            with open(polku, "w", encoding="utf-8") as f:
                f.write(DOM_JS + skripti + AJO_JS)
            self.vastaus = "Jatkovastaus."
            r = subprocess.run(["node", polku, "http://%s:%d" % (LOOP, self.srv.server_address[1]), self.ev],
                               stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        tulos = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(tulos["nakyi"])
        self.assertEqual(len(tulos["rivit"]), 1)
        self.assertIn("Keksitty eilinen aihe", tulos["rivit"][0])
        self.assertEqual(tulos["kid"], vanha)
        self.assertNotEqual(tulos["alku"], vanha)
        self.assertTrue(tulos["piilossa"])
        self.assertEqual(tulos["viestit"][:2], [["v tony", "Keksitty eilinen aihe"], ["v aivo", "Keksitty vastaus eilen."]])
        historia = self.tila.yks.lue(vanha)
        self.assertEqual([(v["rooli"], v["teksti"]) for v in historia],
                         [("tony", "Keksitty eilinen aihe"), ("aivo", "Keksitty vastaus eilen."),
                          ("tony", "Jatketaan eilisest\u00e4"), ("aivo", "Jatkovastaus.")])
        self.assertEqual(self.tila.yks.lue(tulos["alku"]), [])        # sivun latauksen tyhja keskustelu ei saanut viestia


if __name__ == "__main__":
    unittest.main()
