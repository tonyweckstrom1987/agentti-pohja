# lisaa-skannerit.sh — ajo-ohje Tonylle (PowerShell)

Kirjoita jokaisessa komennossa merkinnän `<isannan-osoite>` tilalle (kulmasulkeet mukaan lukien) Proxmox-isännän oma osoite; sitä ei kirjata tähän, koska repo on julkinen.

Asentaa nikto + sqlmap olemassa olevaan ajokonttiin CT128 (nmap+ffuf jo siellä).
A872-tarkastettu (HYVÄKSYTTY, PR #668). Aja komennot YKSITELLEN, lue tuloste ennen seuraavaa.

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
ec1dba9d207420efb25f6e99d8158ff5936903549503e3c7ede972506d67e707  lisaa-skannerit.sh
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
937864f9e95c4b9826bc114ab1999e51dc7aab3d894b2e71a0c63ec8acafe57e  lisaa-zap.sh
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
"OK ei internetia ikkunan sulkemisen jalkeen (...:443 estetty)" → "OK ei sudoa" → "OK ZAP asennettu:
/opt/zap/zap.sh (versio 2.17.0), java laytyy" → "== valmis". Peruutus: `pct rollback 128 ennen-zap-<aika>`.

Huom ZAP:sta: eristetyssä kontissa ZAP ei voi päivittää lisäosia (ei internetiä) — aja agentilla
`-silent`-lipulla (ei lisäosapäivityksiä). Aktiivinen/passiivinen skannaus kohdetta vastaan toimii silti.

## Huom
- Asennusikkuna sulkeutuu aina (trap + nft timeout 1h varaverkkona), ja eristys todennetaan lopuksi (ei internetiä).
- Maksullinen Juice Shop -ajo (skannerien käyttö agentilla) on eri vaihe ja vaatii erillisen kyllä (A1291).
