# lisaa-skannerit.sh — ajo-ohje Tonylle (PowerShell, isäntä 100.87.110.22)

Asentaa nikto + sqlmap olemassa olevaan ajokonttiin CT128 (nmap+ffuf jo siellä).
A872-tarkastettu (HYVÄKSYTTY, PR #668). Aja komennot YKSITELLEN, lue tuloste ennen seuraavaa.

## Edellytykset
- luo-ajoverkko.sh + luo-ajokontti.sh on ajettu (silta AJOSILTA, nft-taulu aivo_ajoverkko joukkoineen "asennus").
- /root/aivo-kontit/asetukset sisältää NIMIPALVELIN:n, JOKA ON SAMA kuin luo-ajoverkko.sh:n ajossa.
  (Jos eri, §1 pysäyttää ennen muutoksia — tarkoituksella.)

## 1) Haku haarasta + sha256-varmistus (molemmat tiedostot samaan kansioon)
```powershell
ssh root@100.87.110.22 "set -e; d=/root/aivo-kontit/aivo-harjoitus; mkdir -p \$d; b=yo/lisaa-skannerit-ct128; for f in yhteiset.sh lisaa-skannerit.sh; do curl -fsSL \"https://raw.githubusercontent.com/tonyweckstrom1987/agentti-pohja/\$b/isanta/aivo-harjoitus/\$f\" -o \"\$d/\$f\"; done; sha256sum \$d/yhteiset.sh \$d/lisaa-skannerit.sh"
```
Odotetut summat (jos EIVÄT täsmää, ÄLÄ jatka):
```
df63720ec000a32de30601c9a9f06f00542f17769245702bf47c182dbf86a457  yhteiset.sh
ec1dba9d207420efb25f6e99d8158ff5936903549503e3c7ede972506d67e707  lisaa-skannerit.sh
```
Lue halutessasi läpi: `ssh root@100.87.110.22 "less /root/aivo-kontit/aivo-harjoitus/lisaa-skannerit.sh"`

## 2) Kuiva-ajo (ei muuta mitään)
```powershell
ssh root@100.87.110.22 "cd /root/aivo-kontit/aivo-harjoitus && bash lisaa-skannerit.sh --ajo 128 --kuiva"
```
Odotettu: rivejä "KUIVA + ..." (snapshot ennen-skannerit-<aika>, nft add ... asennus, apt-get install ... nikto sqlmap, nft delete ... asennus), loppurivi "pct rollback 128 ennen-skannerit-<aika>". EI saa näkyä "+ pct" eikä "+ nft".

## 3) Varsinainen ajo (vasta kun kuiva näytti oikealta)
```powershell
ssh root@100.87.110.22 "cd /root/aivo-kontit/aivo-harjoitus && bash lisaa-skannerit.sh --ajo 128 --aja"
```
Odotettu onnistuessa (keskeiset): "OK CT128 on olemassa" → "OK joukko asennus" → "OK taulu sallii nimipalvelimen ..." → "+ pct snapshot 128 ennen-skannerit-..." → apt-tulosteet → "OK asennusikkuna suljettu" → "OK ei tailscale/tor/wg/openvpn" → "OK ei internetia ikkunan sulkemisen jalkeen (...:443 estetty)" → "OK ei sudoa" → työkaluversiot (nmap, ffuf, nikto, sqlmap) + "OK nikto asennettu: ..." / "OK sqlmap asennettu: ..." → "== valmis: skannerit asennettu CT128, eristys palautettu."

## Peruutus (jos jokin menee pieleen)
Ota snapshot-nimi tulosteesta/lokista ja aja:
```powershell
ssh root@100.87.110.22 "pct rollback 128 ennen-skannerit-<aika>"
```
Onnistuneen ajon jälkeen snapshotin voi poistaa: `pct delsnapshot 128 ennen-skannerit-<aika>`.

## Huom
- Asennusikkuna sulkeutuu aina (trap + nft timeout 1h varaverkkona), ja eristys todennetaan lopuksi (ei internetiä).
- ZAP ei ole mukana (ei Debianin paketti). Jos haluat ZAP:n, se on erikseen (laajempi ikkuna + Java) — kerro, niin suunnittelen.
- Maksullinen Juice Shop -ajo (skannerien käyttö agentilla) on eri vaihe ja vaatii erillisen kyllä (A1291).
