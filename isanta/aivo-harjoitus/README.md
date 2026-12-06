# Aivon harjoitusympäristön isäntäskriptit (R3)

Nämä skriptit rakentavat Aivon eristetyn harjoitusympäristön Proxmox-isännälle: kolme sisäistä siltaa, oman nft-taulun, ajokontin ja kohdekontin sekä estotestit. Suunnitelma on docs-repossa: `claude-jono/suunnitelmat/aivo-oppimistiimi-rakennus.md` §1 (Eristetty ajoympäristö) ja vaiheistus `aivo-rakennus-3-kehitys.md` (R3).

Skriptit ajetaan isännällä rootina ja vain bashilla. Ne kirjoitettiin ajoissa 2026-12-05-06, -08 ja -09 (docs-repo `claude-jono/tulokset/`). Niitä ei ole vielä ajettu `--aja`-tilassa.

## Tiedostot

| Tiedosto | Tehtävä |
|---|---|
| `yhteiset.sh` | Yhteiset funktiot (tila, loki, ajolukko, tarkistukset). Ei aja mitään itse. |
| `luo-ajoverkko.sh` | Luo ohjaus-, ajo- ja kohdesillan sekä nft-taulun `aivo_ajoverkko`. |
| `liita-122.sh` | Liittää kontin 122 ohjaussiltaan uudella liitännällä ja lisää reitit ajo- ja kohdeverkkoon. `--irrota` poistaa liitännän. |
| `luo-ajokontti.sh` | Luo ajokontin (unprivileged Debian 13, vain ajosillassa). |
| `luo-kohdekontti.sh` | Luo kohdekontin ja asentaa harjoitussovelluksen ilman internetyhteyttä. |
| `estotestit.sh` | Todistaa sallitut ja kielletyt suunnat. Ei muuta mitään. |
| `puhdas.sh` | Ottaa tilannekuvan `puhdas` molemmista konteista kerran luonnin jälkeen. |
| `nollaa.sh` | Palauttaa kontit tilannekuvaan `puhdas` ennen jokaista harjoitusta. |
| `peru-kontit.sh` | Pysäyttää kontit ja sulkee käytön. Ei poista kontteja. |
| `peru-ajoverkko.sh` | Poistaa luo-ajoverkko.sh:n sillat, taulun ja tiedostot. |

## Ajojärjestys

Rakennus:

1. `luo-ajoverkko.sh`
2. `liita-122.sh`: lisää kontille 122 uuden liitännän (vapaa `netN`) ohjaussiltaan osoitteella `OHJAUS_IP` ilman yhdyskäytävää ja reitit ajo- ja kohdeverkkoon `OHJAUS_GW`:n kautta. Kontin oletusreitti ja nykyiset liitännät (`net0`) pysyvät ennallaan, ja skripti tarkistaa sen lopuksi. Se pysähtyy, jos kontilla on jo liitäntä ohjaussillassa tai jos osoite on jo käytössä. Reitit eivät säily kontin 122 uudelleenkäynnistyksen yli: aja silloin `liita-122.sh --reitit`. `estotestit.sh` tarvitsee nämä reitit.
3. `luo-ajokontti.sh`
4. `luo-kohdekontti.sh`
5. Käynnistä ajo- ja kohdekontti (`pct start <CT>`). Luontiskriptit pysäyttävät kontin lopuksi, ja `estotestit.sh` merkitsee pysähtyneen kontin kaikki suunnat VIRHE-riveiksi.
6. `estotestit.sh`: kaikkien rivien pitää olla OK ennen R4:ää.
7. `puhdas.sh`: kerran, kun estotestit ovat menneet läpi. Skripti pysäyttää kontit ennen tilannekuvaa.

Ennen jokaista harjoitusta ajetaan `nollaa.sh`.

Peruutus:

1. `peru-kontit.sh`: pysäyttää kontit, mutta ei irrota niiden verkkoliitäntöjä.
2. `liita-122.sh --irrota`: poistaa kontin 122 ohjaussillassa olevan liitännän eikä mitään muuta. Irrota lisäksi ajo- ja kohdekontin `net0` (`pct set <CT> --delete net0`) ja päätä Tonyn kanssa, mitä tehdään `puhdas`-tilannekuville. `peru-ajoverkko.sh` pysähtyy (PYSAHDYS), jos jonkin kontin asetus tai tilannekuva viittaa vielä siltoihin.
3. `peru-ajoverkko.sh`

## Aja ensin kuivana

Aja jokainen skripti ensin valitsimella `--kuiva`. Kuiva-ajo tulostaa komennot riveillä, jotka alkavat sanalla `KUIVA`, eikä muuta isäntää eikä kontteja. Se kirjoittaa vain lokin ja ajolukon lokikansioon. Lue tuloste ja vasta sitten aja sama komento valitsimella `--aja`. Ilman valitsinta skripti pysähtyy.

Ennen ensimmäistä `--aja`-ajoa ota tilannekuva kontista 122, esimerkiksi `pct snapshot 122 ennen-aivo-r3`. Tämä koskee myös `liita-122.sh`:ta, joka muuttaa kontin 122 asetuksia. Jos liitos kaatuu kesken, skripti poistaa itse lisäämänsä liitännän. Isännän verkkoasetuksista ei voi ottaa tilannekuvaa `pct`:llä. Siksi `luo-ajoverkko.sh` tallentaa ennen muutosta interfaces-tiedoston, osoitteet, reitit ja nft-säännöt kansioon `/root/aivo-kontit/ajoverkko/ennen-<aika>` ja peruu omat muutoksensa, jos ajo kaatuu kesken. Aja verkkoskriptit mieluiten tmuxissa, jotta yhteyden katkeaminen ei keskeytä ajoa.

Lokit menevät kansioon `/root/aivo-kontit/loki/` (muutettavissa muuttujalla `AIVO_KONTIT_DIR`). Ajolukko estää kahden skriptin yhtäaikaisen ajon.

## Asetukset ja pakolliset parametrit

Verkot, osoitteet ja nimipalvelin ovat yhdessä asetustiedostossa. Oikea tiedosto on vain isännällä (oletus `/root/aivo-kontit/asetukset`), eikä sitä viedä repoon. Skriptit lukevat sen valitsimella `--asetukset TIEDOSTO` tai oletuspolusta. Mallina on `asetukset.esimerkki`, jossa on vain RFC 5737 -dokumentaatio-osoitteita. Ne kelpaavat vain `--kuiva`-ajoon.

Tiedostoa ei ajeta komentotulkissa. Skripti hyväksyy vain rivit `NIMI=arvo` ja `NIMI="arvo arvo"` sekä tunnetut nimet. Muu rivi pysäyttää ajon paluukoodilla 2. Ympäristömuuttuja voittaa tiedoston arvon. Pakollisilla parametreilla ei ole oletuksia.

`NIMIPALVELIN` on mallissa tyhjä, koska valinta on Tonyn avoin päätös. `luo-ajoverkko.sh` käyttää sitä nft-säännössä ja `luo-ajokontti.sh` kontin nimipalvelimena. `luo-ajokontti.sh` tarkistaa lisäksi, että taulu sallii juuri tämän osoitteen. Ilman arvoa molemmat kieltäytyvät paluukoodilla 2.

| Skripti | Pakolliset |
|---|---|
| `luo-ajoverkko.sh` | `OHJAUSSILTA`, `AJOSILTA`, `KOHDESILTA`, `OHJAUS_IP`, `OHJAUS_GW`, `AJO_IP`, `AJO_GW`, `KOHDE_IP`, `KOHDE_GW`, `VALITTAJA_PORTTI`, `VARATUT`, `NIMIPALVELIN` |
| `luo-ajokontti.sh` | `--ajo CT`, `AJOSILTA`, `AJO_IP`, `AJO_GW`, `NIMIPALVELIN`, `INTERNET_TESTI` |
| `luo-kohdekontti.sh` | `--kohde CT`, `KOHDESILTA`, `KOHDE_IP`, `KOHDE_GW`, `INTERNET_TESTI` |
| `liita-122.sh` | `OHJAUSSILTA`, `OHJAUS_IP`, `OHJAUS_GW`, `AJO_IP`, `KOHDE_IP` (`--irrota`: vain `OHJAUSSILTA`) |
| `estotestit.sh` | ympäristömuuttujina: `AJO_CT`, `KOHDE_CT`, `AJO_IP`, `KOHDE_IP`, `VALITTAJA_PORTTI`, `KIELLETTY_122`, `REITITIN`, `TAILNET`, `HAKUKONTTI`, `ISANTA` (suositus: myös `INTERNET_IP`) |
| `puhdas.sh` | `--ajo CT`, `--kohde CT`, `AJOSILTA`, `KOHDESILTA` |
| `nollaa.sh` | `--ajo CT`, `--kohde CT`, `AJOSILTA`, `KOHDESILTA`, `AJO_IP`, `AJO_GW`, `KOHDE_IP`, `KOHDE_GW`, `INTERNET_TESTI` |
| `peru-kontit.sh` | `--ajo CT` ja/tai `--kohde CT` |
| `peru-ajoverkko.sh` | ei pakollisia: sillat luetaan skriptin omasta interfaces-tiedostosta |

`*_IP` on kontin osoite ja peite (muotoa `a.b.c.d/nn`, `--aja`-tilassa aliverkon pitää olla 10-alkuisessa yksityisessä verkossa). `*_GW` on isännän osoite samassa sillassa. `VARATUT` on isännän tunnettujen verkkojen lista, johon uudet aliverkot eivät saa osua. `INTERNET_TESTI` on julkinen osoite, jonka TCP 443 -portin pitää olla estetty konteista. Valinnaiset parametrit on kuvattu kunkin skriptin alun kommentissa.

Testi ajaa skriptit kuivana mallitiedostolla, joten malli pysyy toimivana.

## Turvarajat

Skriptit tarkistavat siltojen nimet (vmbr0–vmbr4 ja ulosmenosilta on kielletty), aliverkkojen päällekkäisyyden, konttien asetukset ja lukot.

Ajo- ja kohdekontin sekä kontin 122 ohjausliitännän asetus on `firewall=0`. Asetus `firewall=1` ei kytke konttia suoraan siltaan, vaan Proxmoxin välisillan `fwbr<CT>i<N>` ja veth-parin `fwln`/`fwpr` kautta. Silloin sillassa näkyy vain portti `fwpr<CT>p<N>`, eikä porttitarkistus voi sitoa sitä tiettyyn konttiin. Lisäksi Proxmoxin palomuuri voisi pudottaa paketteja ennen ajoverkon taulua, jolloin estotestien laskuritodiste ei enää osoittaisi, että juuri taulu esti yhteyden. Rajat hoitaa ajoverkon nft-taulu. Siksi skriptit hylkäävät `firewall=1`:n ja `fwbr`-, `fwln`- ja `fwpr`-liitännät, ja sillassa sallitaan vain kontin oma portti `veth<CT>i<N>`. Estotestit tarkistavat saman ajo- ja kohdekontista.

`luo-ajoverkko.sh` tarkistaa, ettei mikään kontti tai virtuaalikone viittaa uuteen siltaan. Tarkistus käyttää nullglobia (`silta_viitattu` tiedostossa `yhteiset.sh`). Ilman sitä tarkistus ei laukea isännällä, jolla ei ole virtuaalikoneita, koska grep palauttaa arvon 2 puuttuvasta tiedostosta myös osuman löytyessä. Ne eivät poista kontteja eivätkä tilannekuvia. Näitä tarkistuksia ei saa poistaa ilman Tonyn päätöstä.

## Testit

`test/test_aivo_harjoitus_skriptit.py` ajaa jokaiselle skriptille `bash -n`:n, kuiva-ajon esimerkkiparametreilla sekä virhetapaukset (pakollinen parametri puuttuu, tila puuttuu, tuntematon valitsin). Testi piilottaa PATHista komennot `pct`, `nft`, `ip` ja muut isännän hallintakomennot, eikä se koskaan anna valitsinta `--aja`.

```
python3 -m unittest test.test_aivo_harjoitus_skriptit -v
```
