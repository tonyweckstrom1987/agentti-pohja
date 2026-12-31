# lisaa-skannerit.sh — ajo-ohje Tonylle (PowerShell)

Kirjoita jokaisessa komennossa merkinnän `<isannan-osoite>` tilalle (kulmasulkeet mukaan lukien) Proxmox-isännän oma osoite; sitä ei kirjata tähän, koska repo on julkinen.

Asentaa nikto + sqlmap olemassa olevaan ajokonttiin CT128 (nmap+ffuf jo siellä).
Tarkastuksen tila näkyy PR:n #668 kommenteista. Aja komennot YKSITELLEN, lue tuloste ennen seuraavaa.

## Edellytykset
- luo-ajoverkko.sh + luo-ajokontti.sh on ajettu (silta AJOSILTA, nft-taulu aivo_ajoverkko joukkoineen "asennus").
- /root/aivo-kontit/asetukset sisältää NIMIPALVELIN:n, JOKA ON SAMA kuin luo-ajoverkko.sh:n ajossa.
  (Jos eri, §1 pysäyttää ennen muutoksia — tarkoituksella.)

## 1) Haku haarasta + sha256-varmistus (molemmat tiedostot samaan kansioon)
```powershell
ssh root@<isannan-osoite> "set -e; d=/root/aivo-kontit/aivo-harjoitus; mkdir -p \$d; b=yo/lisaa-skannerit-ct128; for f in yhteiset.sh lisaa-skannerit.sh; do curl -fsSL \"https://raw.githubusercontent.com/tonyweckstrom1987/agentti-pohja/\$b/isanta/aivo-harjoitus/\$f\" -o \"\$d/\$f\"; done; sha256sum \$d/yhteiset.sh \$d/lisaa-skannerit.sh"
```
Odotetut summat (jos EIVÄT täsmää, ÄLÄ jatka):
```
df63720ec000a32de30601c9a9f06f00542f17769245702bf47c182dbf86a457  yhteiset.sh
4312ade56933562a9c47cb6e8f49f35be6709e3baf36390bb35613ee96a0fce4  lisaa-skannerit.sh
```
Lue halutessasi läpi: `ssh root@<isannan-osoite> "less /root/aivo-kontit/aivo-harjoitus/lisaa-skannerit.sh"`

## 2) Kuiva-ajo (ei muuta mitään)
```powershell
ssh root@<isannan-osoite> "cd /root/aivo-kontit/aivo-harjoitus && bash lisaa-skannerit.sh --ajo 128 --kuiva"
```
Odotettu: rivejä "KUIVA + ..." (snapshot ennen-skannerit-<aika>, nft add ... asennus, apt-get install ... nikto sqlmap, nft delete ... asennus), loppurivi "pct rollback 128 ennen-skannerit-<aika>". EI saa näkyä "+ pct" eikä "+ nft".

## 3) Varsinainen ajo (vasta kun kuiva näytti oikealta)
```powershell
ssh root@<isannan-osoite> "cd /root/aivo-kontit/aivo-harjoitus && bash lisaa-skannerit.sh --ajo 128 --aja"
```
Odotettu onnistuessa (keskeiset): "OK CT128 on olemassa" → "OK joukko asennus" → "OK taulu sallii nimipalvelimen ..." → "+ pct snapshot 128 ennen-skannerit-..." → apt-tulosteet → "OK asennusikkuna suljettu" → "OK ei tailscale/tor/wg/openvpn" → "OK ei internetia ikkunan sulkemisen jalkeen (...:443 estetty)" → "OK ei sudoa" → työkaluversiot (nmap, ffuf, nikto, sqlmap) + "OK nikto asennettu: ..." / "OK sqlmap asennettu: ..." → "== valmis: skannerit asennettu CT128, eristys palautettu."

## Jos tulosteessa on VIRHE (koskee myös lisaa-zap.sh:ta)
OK-rivi tulostuu vain, kun tarkistus onnistui. Jokainen VIRHE lopettaa ajon nollasta poikkeavaan paluukoodiin.
- "asennusikkunan poisto ei onnistunut": ikkuna on auki tai sen tilaa ei tiedetä. Skripti yrittää sulkea sen lopuksi vielä kerran. Jos viimeinen ikkunaa koskeva rivi ei ole "OK asennusikkuna ...", aja tulosteen "Sulje kasin" -komento isännällä. Muuten ikkuna sulkeutuu vasta aikarajalla (oletus 1 h).
- "verkkokoe ei onnistunut" tai "ohjelmatarkistus ei onnistunut": eristystä ei ole todennettu. Selvitä syy tai peruuta.
- "internet auki ikkunan jalkeen" tai "kontissa ... on kielletty ohjelma": peruuta.

"OK asennusikkuna ei ole auki (...)" on kunnossa: aikaraja ehti sulkea ikkunan ennen skriptiä.

## Peruutus (jos jokin menee pieleen)
Ota snapshot-nimi tulosteesta/lokista ja aja:
```powershell
ssh root@<isannan-osoite> "pct rollback 128 ennen-skannerit-<aika>"
```
Onnistuneen ajon jälkeen snapshotin voi poistaa: `pct delsnapshot 128 ennen-skannerit-<aika>`.

## ZAP (headless) — erillinen skripti lisaa-zap.sh (aja skannerien jälkeen)
ZAP ei ole Debianin paketti: isäntä hakee tarballin, tarkistaa sha256 ja työntää sen konttiin
(`pct push`) — konttiin ei avata uutta verkkoa. Java tulee apt-ikkunasta. Pinnattu ZAP 2.17.0.

1) Haku + sha256 (lisää lisaa-zap.sh samaan kansioon; yhteiset.sh on jo haettu yllä):
```powershell
ssh root@<isannan-osoite> "set -e; d=/root/aivo-kontit/aivo-harjoitus; b=yo/lisaa-skannerit-ct128; curl -fsSL \"https://raw.githubusercontent.com/tonyweckstrom1987/agentti-pohja/\$b/isanta/aivo-harjoitus/lisaa-zap.sh\" -o \"\$d/lisaa-zap.sh\"; sha256sum \$d/lisaa-zap.sh"
```
Odotettu summa (jos ei täsmää, älä jatka):
```
c515f8dc8c7d95ffe1ffdc7c2b1628a1b58302c40846e9f0fda6e740070e45e0  lisaa-zap.sh
```
2) Kuiva-ajo:
```powershell
ssh root@<isannan-osoite> "cd /root/aivo-kontit/aivo-harjoitus && bash lisaa-zap.sh --ajo 128 --kuiva"
```
3) Varsinainen ajo (lataa ~250 MB isännälle + apt java, kestää muutaman minuutin):
```powershell
ssh root@<isannan-osoite> "cd /root/aivo-kontit/aivo-harjoitus && bash lisaa-zap.sh --ajo 128 --aja"
```
Odotettu lopuksi: "OK ZAP sha256 tasmaa (2.17.0)" → Java-asennus → "OK asennusikkuna suljettu" →
"OK ei internetia ikkunan sulkemisen jalkeen (...:443 estetty)" → "OK ei sudoa" → "java: openjdk version ..." →
"OK ZAP asennettu: /opt/zap/zap.sh (versio 2.17.0), java toimii" → "== valmis". Peruutus: `pct rollback 128 ennen-zap-<aika>`.

Huom ZAP:sta: eristetyssä kontissa ZAP ei voi päivittää lisäosia (ei internetiä) — aja agentilla
`-silent`-lipulla (ei lisäosapäivityksiä). Aktiivinen/passiivinen skannaus kohdetta vastaan toimii silti.

## Huom
- Skripti sulkee asennusikkunan myös virheen jälkeen, ja nft:n aikaraja (oletus 1 h) on varalla. Eristys todennetaan vain, jos ajo etenee todennusvaiheeseen; keskeytyneessä ajossa sitä ei välttämättä todenneta.
- Maksullinen Juice Shop -ajo (skannerien käyttö agentilla) on eri vaihe ja vaatii erillisen kyllä (A1291).
