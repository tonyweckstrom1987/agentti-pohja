# lue_sivu -työkalu: Varjon sivunluku (verkkotila vaihe 1, lisäosapuoli)

`lue_sivu` on OpenClaw-tool-lisäosa, jolla yksityinen agentti (Varjo) voi lukea yhden https-sivun tekstin. Työkalu kutsuu **vain** kontin omaa hakusovitinta osoitteessa `http://127.0.0.1:8899/sivu`; se ei koskaan avaa yhteyttä suoraan internetiin. Kaikki sallinta ja verkkoraja on hakusovittimessa ja hakuvälittäjässä (ks. `docs/openclaw-sivu.md`), ei tässä lisäosassa.

**Riippuvuus:** vaatii, että hakusovittimen `/sivu`-reitti on asennettu CT126:een (PR, joka lisää `isanta/openclaw/hakusovitin.py`:n `/sivu`-reitin). Asenna se ensin.

**Tila:** lähdekoodi (`src/index.ts`) on kirjoitettu ja tarkastettu. **Sitä ei ole vielä käännetty eikä validoitu** — työympäristön Node on liian vanha OpenClaw'n plugin-SDK:lle (vaatii Node 24.22.1+/26.12.1+). Käännös ja `openclaw plugins validate` tehdään CT126:n toolchainilla (`/opt/node`), ja vasta sen läpäisy on todiste toimivuudesta.

## Rakennus ja validointi (CT126, käyttäjä openclaw, Node /opt/node)

Jotta paketin versiot (typebox, openclaw, typescript) vastaavat kontin OpenClaw'ta, käytä OpenClaw'n omaa scaffoldia äläkä käsin kirjoitettuja versioita:

1. `openclaw plugins init lue-sivu --name "Lue sivu"` → luo `package.json`, `tsconfig.json`, `openclaw.plugin.json`, `src/index.ts` oikeilla kiinnitetyillä versioilla.
2. Korvaa `src/index.ts` tämän repon tiedostolla `isanta/openclaw/lue-sivu-plugin/src/index.ts` (vertaa tiiviste ennen korvausta).
3. `npm install` ja `npm run plugin:build` (= `tsc` + `openclaw plugins build --entry ./dist/index.js`).
4. `npm run plugin:validate` → odotettu tuloste `Plugin lue-sivu is valid.`

Lähdekoodi on repossa versionhallinnassa; scaffoldin muut tiedostot (package.json ym.) syntyvät `init`-komennolla oikeilla versioilla, joten niitä ei kiinnitetä tähän.

## Asennus CT126:een: plugins.load.paths + allow-listat

Lisäosa on yksi paikallinen tiedosto, joten se otetaan käyttöön **asetusmuutoksella** (ei npm-asennusta) samalla turvallisella kaavalla kuin sisäiset lisäosat (`lisaa-sisainen-lisaosa.sh`): asennuslukitus (`security.installPolicy`) pysyy päällä, ja muutosjoukko tarkistetaan ennen vaihtoa. Sallittu muutos on **vain**:

- `plugins.load.paths`: lisää rakennetun tiedoston polku (käännetty `dist/index.js` kontissa).
- `plugins.allow`: lisää id `lue-sivu`.
- Työkalun `lue_sivu` näkyvyys vaatii **kaikki kolme** allow-listaa (OpenClaw 2026.12.5): ylätason `tools.allow`, hiekkalaatikon `tools.sandbox.tools.allow` **ja** yksityisen agentin oma `tools.allow` (Varjo). Muiden agenttien lohkoja ei muuteta.

Mikä tahansa muu ero asetuksessa pysäyttää muutoksen ennen vaihtoa. Jokainen palvelinkomento ja config-muutosskripti A872-tarkastajan kautta, ja asennus vasta Tonyn kyllällä.

## Peruutus

Poista `plugins.load.paths`-rivi, `plugins.allow`-id `lue-sivu` ja `lue_sivu` kolmesta allow-listasta; käynnistä Gateway uudelleen. Hakusovittimen `/sivu`-reitti ja salli-lista voivat jäädä — ilman lisäosaa agentti ei vain osaa kutsua niitä.

## Käytös (src/index.ts)

- Parametri `url` (vain https). Kutsuu `GET http://127.0.0.1:8899/sivu?url=<url>`.
- Osoite ei sallittu → sovitin palauttaa `odottaa_vahvistusta`; työkalu nostaa virheen, jossa kerrotaan ettei sivua luettu (osoite on lisättävä sallittujen listalle `sivu-salli`-komennolla).
- Onnistuessa palauttaa sivun tekstin (enintään 30 000 merkkiä), lopullisen osoitteen, uudelleenohjausten määrän ja sisältötyypin.
- `redirect: "error"`: lisäosaan ei saa tulla uudelleenohjausta (ne hoituvat välittäjässä). Aikaraja 60 s. Ei työtilaa, ei tunnuksia.
