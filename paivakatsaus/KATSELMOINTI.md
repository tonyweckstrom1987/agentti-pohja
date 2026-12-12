# Katselmointi R1: paivakatsaus-koodin turvallisuus ja oikeellisuus (vain luku)

Paivamaara: 13.10.2026. Tila: HEAD d86dd82 + versioimattomat muutokset (collectors, llm, profiili, proposals, render, run, send, testit, DEPLOY, systemd/).
Tama tiedosto on ainoa kirjoitettu tiedosto. Mitaan koodia, testia tai konfiguraatiota ei muutettu. Ei verkkokutsuja, ei LLM-/Telegram-kutsuja,
/etc/paivakatsaus.env:iin tai .env-tiedostoihin ei kosketa. Testeja ei ajettu tassa katselmoinnissa.

**Pyynto katkesi.** Viesti loppui kohtaan "1. Aikavyohyke: run.py ja send.py kayttavat paikallista paivaa, kun taas llm.py," eika muita
"KATSO TARKASTI" -kohtia tullut. Kohta 1 on kasitelty tarkasti alla (osio 1). Lisaksi tein yleisen katselmoinnin koko koodille (osio 2).
Laheta loput kohdat, niin tarkistan ne erikseen.

## Mita luin

- Kokonaan rivinumeroin: run.py, send.py, llm.py.
- Osittain rivinumeroin: proposals.py (rivit 28-235 ja 270-330), config.py (24-95), render.py (28-70), collectors.py (36-75).
- Vain grep (rivinumerot): collectors.py (aikakasittely), profiili.py, DEPLOY.md, systemd/paivakatsaus.service ja .timer.
- Testitiedostoja en lukenut tassa katselmoinnissa (kirjoitin ne itse aiemmin); testikattavuudesta puhun vain nimien ja muistin perusteella.
- Mitaan ei ajettu, joten ajonaikaiset vaitteet (esim. Telegramin linkkien tunnistus) ovat luettuja tai ei varmoja.

"Koodi on laki": mikaan alla oleva ehdotus ei loysenna rajaa (budjetit, kutsuraja, polkujen sallilista, turvasaannot). Ehdotukset joko
tiukentavat tai siirtavat rajan paikkaa samana pysyvana. Ehdotus, joka koskee config.py:ta, vaatii Tonyn luvan ennen toteutusta.

## Yhteenveto (tarkeysjarjestyksessa)

| # | Vakavuus | Aihe | Paikka |
| --- | --- | --- | --- |
| 1 | Keskitaso | Aikavyohyke: paiva maaritellaan kahdella tavalla (paikallinen vs UTC) | run.py:78, send.py:56,110, llm.py:66, proposals.py:143, collectors.py:113,126,169 |
| 2 | Keskitaso | "Ei linkkeja" ei kata paljaita verkkotunnuksia, @-mainintoja eika mailto:/tg:-linkkeja | llm.py:48, render.py:32-36 |
| 3 | Keskitaso | API-avain seuraa uudelleenohjauksia ja kulkee selkoteksti-HTTP:lla | llm.py:216-221, config.py:75-76, send.py:91-94 |
| 4 | Keskitaso | "kulukatto"-ilmoitus ja lukko myos kirjanpitovirheessa | llm.py:84,95,249, run.py:155-166 |
| 5 | Keskitaso | Kulukirjanpidon luku-tarkistus-kirjoitus ilman lukitusta (rinnakkaisajo ohittaa katot) | llm.py:241-247, 289-298 |
| 6 | Keskitaso | Ehdotusnumeroiden uudelleenkaytto: vanha viesti voi hyvaksya uuden ehdotuksen | proposals.py:211-218 |
| 7 | Matala | Kulukirjanpidon poisto nollaa katot | llm.py:79-80 |
| 8 | Matala | Telegram-lahetys: kilpailutilanne ja tuplalahetys uudelleenyrityksessa | send.py:117-139 |
| 9 | Matala | Profiilin ja datakansioiden oikeudet liian avoimet DEPLOYssa | DEPLOY.md:35-36 |
| 10 | Matala | Profiilisuodatin ei tunnista yleisia salaisuuskuvioita | profiili.py:22-27 |
| 11 | Matala | systemd-kovennus vajaa; poistumiskoodi 2 on kahdella merkityksella | systemd/paivakatsaus.service:14-22, run.py:28,208-213 |
| 12 | Matala | Ehdotustiedostojen luku: TOCTOU, dry-runin mkdir, osittainen luonti | proposals.py:49,55-64,131, run.py:171-178 |
| 13 | Info | Toteuttamaton komentokasittelija: ryhmachat, hiljaiset virheet, pollauksen vaatimukset | proposals.py:262-287 |
| 14 | Info | Kovakoodatut hinnat, hiljaiset kirjanpitovirheet, privaattiapufunktio, ym. | llm.py:25-26,128-130,297-298, render.py:32 |

## 1. Aikavyohyke (pyydetty kohta)

### Tilanne

| Moduuli | Rivi | Mita "paiva" tarkoittaa |
| --- | --- | --- |
| run.py | 78-79 | `datetime.now(timezone.utc).astimezone()` = JARJESTELMAN paikallinen aika; `paiva = aika.date()` (nyt Europe/Helsinki, koska Tony asetti sen) |
| send.py | 56, 110 | sama paikallinen paiva: lukkotiedosto `YYYY-MM-DD.sent` ja `onko_lahetetty` |
| render.py | otsikko(paiva) | run.py:n paikallinen paiva (viestin otsikko) |
| profiili.py | 86 | oletus UTC-paiva; run.py antaa paikallisen |
| llm.py | 65-66, 77 | UTC: kulukirjanpidon `paiva` ja `kuukausi` (kutsuraja 3/pv, paivakatto, kuukausikatto) |
| proposals.py | 142-143, 110, 164 | UTC: ehdotustiedoston paiva nimessa ja `luotu`, vanheneminen 7 pv |
| run.py | 91, 152, 160, 173, 175 | muuntaa `aika`-arvon UTC:ksi ennen llm/proposals/render.lue_tila-kutsuja |
| collectors.py | 113 | tiedoston muokkausaika UTC-paivana (kun nimessa ei ole paivaa) |
| collectors.py | 126, 169 | oletus `tanaan` = UTC; run.py antaa paikallisen paivan |
| trendit/run.py (toinen projekti) | - | kirjoittaa out/-osiot UTC-paivan alle |
| ideat-tiedostojen nimet | - | paikallinen aika (testaa_api/viikkoajo: `time.strftime`) |

UTC-ero Suomessa on +2 h (talvi) tai +3 h (kesa). Paivarajat poikkeavat toisistaan kello 00:00-02:00 (talvi) tai 00:00-03:00 (kesa) paikallista aikaa.

### Vaikutus

- Ajastetut ajot (ti-pe 07:30, ma 08:30 Helsinki = 04:30-06:30 UTC) osuvat aina samalle paivalle kummassakin mittarissa, joten normaalikaytossa virhetta ei synny.
- Kasinajo tai Persistent-jalkikateinen ajo kello 00:00-03:00 paikallista aikaa: viestin otsikko ja lukko ovat paikallisen paivan (D+1),
  mutta LLM-kutsuraja, paiva-/kuukausikatto ja ehdotusten paiva ovat UTC-paivan (D). Seuraus: lukko ja kirjanpito "vaihtavat paivaa" eri hetkina.
  Nimellisesti "3 kutsua/pv" ja "1 viesti/pv" eivat koske samaa paivaa; esimerkiksi kello 01:30 Helsinki tehdyt kutsut kuluttavat edellisen UTC-paivan
  katon, ja aamun 07:30-ajo saa uuden. Katot eivat ylity yhden UTC-paivan sisalla, mutta kayttajan nakokulmasta (paikallinen paiva) kutsuja voi kertya
  jopa 6 ja kustannusta 2 x paivakatto.
- Kuukausirajalla (1. paiva 00:00-03:00 paikallista) kuukausikatto vaihtuu vasta UTC-kuun vaihteessa.
- Tila-rivi viestissa (render.lue_tila, run.py:160) nayttaa UTC-paivan kulut paikallisen paivan otsikon alla.
- Ehdotusten vanheneminen (proposals.py:164) ja numeroiden saman paivan varaus (211-218) lasketaan UTC-paivina; erot ovat enintaan yksi paiva.
- Riippuvuus jarjestelman aikavyohykkeesta: `.astimezone()` ilman argumenttia lukee /etc/localtime-tiedoston. Aikavyohyke oli aiemmin UTC ja Tony vaihtoi sen
  Europe/Helsinkiin. Jos se palaa UTC:ksi (uusi kontti, snapshot-palautus), paikallinen paiva muuttuu UTC-paivaksi ilman koodimuutosta; ajastimet
  (`Europe/Helsinki` unit-tiedostossa) pysyvat oikein, joten ajat ja koodi erkanevat.
- Testit syottavat vain UTC-ajan (esim. 2026-10-14T05:00Z), joten ne eivat paljasta tata eroa (ei testia klo 22:30-23:59 UTC tai DST-vaihteelle).

### Ehdotus (ei toteuteta)

- Maarittele YKSI paivakasite koko projektille. Suositus: kiintea Europe/Helsinki (`zoneinfo.ZoneInfo`) kaikkialla, jossa lasketaan "tanaan" tai kuukausi:
  run.py, send.py, llm.py (`_tanaan`, `lue_kulu`), proposals.py (`_nyt`, luotu-paiva, vanheneminen), render.lue_tila ja collectors.py:n oletukset ja mtime-fallback.
  Tallenna aikaleimat edelleen aikavyohykkeellisina (ISO, offsetilla), mutta laske rajat saman funktion kautta.
- Uusi vakio (esim. `PAIVA_TZ`) kuuluu config.py:hin eli lakeihin, joten se vaatii Tonyn luvan. Raja-arvot (3 kutsua, 0.05 / 2.00 USD) eivat muutu; vain paivan raja
  siirtyy paikalliseen keskiyohon yhdenmukaisesti lukon kanssa.
- Vaihtoehto ilman aikavyohykekirjastoa: kayta UTC:ta kaikkialla (myos send.py:n lukko ja viestin paivays); silloin otsikon paiva voi erota paikallisesta
  kello 00:00-03:00, mika on vaaraton, koska ajastus ei osu siihen.
- Lisaa testit: aika 22:30Z ja 23:30Z talvella ja kesalla, DST-vaihtopaivat (viimeinen sunnuntai maalis- ja lokakuussa), ja testi, joka asettaa
  `TZ=UTC` / `TZ=Europe/Helsinki` ja varmistaa, ettei tulos muutu ilman nyt-parametria.

## 2. Yleiset havainnot

### 2. "Ei linkkeja" ei kata paljaita verkkotunnuksia ja @-mainintoja (Keskitaso, tietoturva)

- llm.py:48 `_URL` poistaa vain muodot `skeema://...` ja `www....`. Mallin vastauksessa oleva `evil.test/phish`, `t.me/joinchat/...`, `bit.ly/x`,
  `mailto:a@b.c`, `tg://resolve?domain=x`, `javascript:...`, sahkopostiosoite tai `@kayttaja` ei poistu. render.kentta (render.py:30-36) jatkaa samasta
  funktiosta. Telegram tunnistaa tavallisesti paljaat verkkotunnukset, sahkopostit, @-maininnat ja `tg://`-linkit napautettaviksi tekstiksi, vaikka
  `disable_web_page_preview` poistaa vain esikatselun (ei varma: Telegramin tarkka tunnistussaanto luettu muistista).
- Datasta (RSS-otsikot, ideat) mallille tuleva injektio voi siis saada napautettavan huijauslinkin Tonyn viestiin, vaikka testit varmistavat vain
  http/https/ftp/www-muodot. `proposals.py`n ehdotustekstit tulevat saman funktion kautta, joten ne perivat saman aukon.
- Ehdotus: sovella samaa tiukkaa suodatinta kaikkiin mallin kenttiin viestissa ja ehdotuksissa: poista tai neutraloi (a) mika tahansa `sana.sana`-muotoinen token
  jossa on vahintaan yksi piste ja TLD-tyylinen paate, (b) `@sana`, (c) `mailto:`, `tel:`, `tg:`, `javascript:`, `data:` -skeemat (kaikki `[a-z]+:` + ei-valilyonti
  kun skeema ei ole tunnettu sana), (d) sahkopostit. Vaihtoehtoisesti sallilista: vain kirjaimet, numerot, valimerkit ja tunnetut lyhenteet. Lisaa testit
  naille tapauksille. Tama tiukentaa; mikaan raja ei loysty.

### 3. API-avain seuraa uudelleenohjauksia ja kulkee selkoteksti-HTTP:lla (Keskitaso, tietoturva)

- llm.py:216-221: `urllib.request.urlopen` seuraa oletuksena HTTP-uudelleenohjauksia (301/302/303) ja kopioi pyyntootsakkeet, mukaan lukien
  `Authorization: Bearer <avain>`, uuteen osoitteeseen (urllib ei poista Authorization-otsaketta vaihdettaessa isantaa; ei varma kaikissa Python-versioissa,
  python3.13 luettu muistista). Jos LiteLLM-palvelin tai valissa oleva laite palauttaa uudelleenohjauksen, avain voi paatya toiselle isannalle.
- config.py:75-76 sallii `http://`-osoitteen; DEPLOY.md ohjeistaa `http://<litellm-osoite>:4000/v1`. Avain kulkee LAN-verkossa selkotekstina, ja sen nakee
  joka pystyy kuuntelemaan verkkoa tai on valissa. Verkon sisalla riski on pieni, mutta se on sama avain, jolla LiteLLM:n budjetti kulutetaan.
- send.py:91-94: Telegram-pyynto seuraa myos uudelleenohjauksia; token on URL-polussa, joten uudelleenohjaus samaan isantaan on vaaraton, mutta ei tarpeen.
- Ehdotus: (a) kayta omaa `urllib.request.build_opener` -avaajaa, jossa HTTPRedirectHandler korvataan versiolla, joka nostaa virheen (ei seurata), seka llm.py:ssa
  etta send.py:ssa; (b) harkitse sallilistaa LLM_BASE_URL:n isannalle (esim. vain <litellm-osoite>) config.py:ssa, jotta ymparistomuuttujan muutos ei voi ohjata avainta
  ja promptia muualle (vaatii Tonyn luvan, tiukentaa); (c) LiteLLM:lle oma, budjettirajattu avain (jo DEPLOY.md:ssa suositeltu). Testi: mock-palvelin, joka vastaa 302:lla,
  ei saa saada Authorization-otsaketta.

### 4. "kulukatto"-ilmoitus ja lukko myos kirjanpitovirheessa (Keskitaso, oikeellisuus)

- llm.py:84, 95, 249 nostavat `LlmEstetty` seka todellisessa kulukatossa etta kun kirjanpito on rikki/lukukelvoton/kirjoituskelvoton. run.py:155-166 kasittelee
  kaikki samalla tavalla: lahettaa viestin "kulukatto (LLM-kutsua ei tehty)", luo lukon ja palauttaa 2.
- Tilapainen levyvika tai `kulu.json`-oikeusongelma aiheuttaa siis harhaanjohtavan ilmoituksen ja estaa varsinaisen katsauksen lahettamisen sille paivalle
  (lukko), vaikka mallia ei olisi syyta estaa muuten kuin varmuuden vuoksi.
- Ehdotus: erottele aliluokat (esim. `LlmKatto` ja `LlmKirjanpitoVirhe`). Kirjanpitovirheessa mallia EI kutsuta (fail closed pysyy), mutta lahetetaan tavallinen
  varaviesti ("Katsaus ilman tiivistysta") ja virhekoodi `kirjanpito_virhe` (koodi 1), ja ilmoitus "kulukatto" vain oikeassa kattotilanteessa. Raja ei loysty.

### 5. Kulukirjanpidon luku-tarkistus-kirjoitus ilman lukitusta (Keskitaso, tietoturva/oikeellisuus)

- llm.py:241-247: `lue_kulu` -> `_tarkista_katot` -> `kirjoita_kulu(varattu)` ei ole atominen kokonaisuus. Kaksi rinnakkaista ajoa (ajastin + kasinajo, tai kaksi
  kasinajoa) voivat molemmat lukea saman tilan, ohittaa saman kattotarkistuksen ja kirjoittaa omat varauksensa; viimeinen kirjoitus jyraa toisen (lost update).
  llm.py:289-298 `_paivita` kirjoittaa koko tilan `varattu`-kopiosta uudelleen lukematta tiedostoa, joten se jyraa myos toisen prosessin varauksen.
- Seuraus: kutsuraja (3/pv) ja kulukatot voivat ylittya rinnakkaisajossa. systemd ei aja samaa unit-instanssia rinnakkain, mutta kasinajo + ajastin on mahdollinen.
- Ehdotus: ota `fcntl.flock` (yksinomainen) erilliseen lukitustiedostoon arkisto/-hakemistossa koko "lue, tarkista, varaa" -jakson ajaksi, ja tee `_paivita`
  uudelleenluku lukon alla (laske delta, ala kirjoita vanhaa kopiota). Testi: kaksi saietta/prosessia, joilla yhteinen kirjanpito, ja kutsuraja 3 -> tasan 3 kutsua.

### 6. Ehdotusnumeroiden uudelleenkaytto (Keskitaso, suunnittelu)

- proposals.py:211-218 vapauttaa numeron heti, kun ehdotus ei ole enaa PENDING. Vanha Telegram-viesti voi nayttaa "3. Tee X", ja kun X on hyvaksytty tai
  vanhentunut, seuraava paiva voi antaa numeron 3 UUDELLE ehdotukselle. Jos Tony myohemmin vastaa vanhan viestin ohjeella `/hyvaksy 3`, hyvaksynta menee uudelle
  ehdotukselle, jota han ei ole nahnyt kyseisessa viestissa. Nyt hyvaksynta on pelkka merkinta, mutta kun se kytketaan johonkin toimintoon, tama on
  sekaannusvaara (confused deputy).
- Ehdotus: (a) laskeva/juokseva tunniste ilman uudelleenkayttoa vanhenemisikkunan (7 pv) aikana, (b) lisaa paivakoodi tunnisteeseen (`/hyvaksy 14-3`),
  tai (c) hyvaksyntaan lyhyt tarkiste (esim. kaksimerkkinen hash tekstista) ja kasittelija vertaa sita. Muodon muutos vaatii `kasittele_komento`n regexin
  paivityksen (nyt vain 1-99, proposals.py:33), eli muutos koskee spesifikaatiota; tee vasta Tonyn hyvaksynnalla.

### 7. Kulukirjanpidon poisto nollaa katot (Matala)

- llm.py:79-80: puuttuva `kulu.json` tulkitaan tyhjaksi kirjanpidoksi. Tiedoston poistaminen (tai arkisto/-hakemiston tyhjennys) nollaa paivan ja kuukauden kulut ja kutsurajan.
  DEPLOY.md mainitsee taman, mutta koodi ei havaitse sita.
- Ehdotus: kirjoita ensimmaisella kayttokerralla erillinen "alustettu"-merkki (esim. `arkisto/.kulu-alustettu` tai kopio `kulu.json.alku`); jos merkki on olemassa mutta
  `kulu.json` puuttuu, kayttaudu kuten rikkinaisen kirjanpidon kanssa (fail closed). Pida myos vuorokausittain kevyt lisaysloki (append-only), josta kokonaiskulu
  voidaan tarkistaa.

### 8. Telegram-lahetys: kilpailutilanne ja tuplalahetys (Matala)

- send.py:117-139: lukon tarkistus (117) ja kirjoitus onnistuneen lahetyksen jalkeen (139) ovat eri hetkina. Rinnakkaiset ajot lahettavat kumpikin viestin.
- send.py:123-137: jos pyynto onnistuu Telegramissa mutta vastaus katoaa (aikakatkaisu, katkennut yhteys, jasennysvirhe), yritetaan uudelleen ja viesti lahtee kahdesti.
  Tama on tiedostettu kompromissi (lukko vasta onnistumisen jalkeen), mutta siita ei ole testia ymparistokohtaisesti eika mittaria.
- send.py:121: `disable_web_page_preview` on Telegram Bot API:n uudemmassa versiossa korvattu `link_preview_options`-kentalla; vanha kentta toimii yhteensopivuuden vuoksi
  (ei varma: lahde muisti).
- Ehdotus: varaa lahetys ennen kutsua yksinomaisella luontitiedostolla (`O_EXCL`, esim. `YYYY-MM-DD.sending`) ja muuta se `.sent`-lukoksi onnistumisen jalkeen;
  vanhentunut `.sending` (esim. yli 10 min) vaatii Tonyn paatoksen. Uudelleenyrityksille: kirjaa lokiin yritysten maara (`laheta_yrityksia=N`) jotta tuplat voi jaljittaa.

### 9. Profiili ja datakansioiden oikeudet DEPLOY.md:ssa (Matala/Keskitaso, yksityisyys)

- DEPLOY.md:35-36: `chmod 755 profiili` ja `chmod 644 tony_profiili.md` tekevat Tonyn henkilokohtaisen profiilin (koulu, tavoitteet) luettavaksi kaikille kontin
  paikallisille kayttajille ja palveluille (esim. github-api tai muut). Palvelukayttaja tarvitsee vain lukuoikeuden.
- Ehdotus: `chown root:paivakatsaus`, hakemisto `750`, tiedosto `640`; sama muille datakansioille (arkisto, ehdotukset: `750`, omistaja palvelukayttaja). Lisaa unit-tiedostoon
  `UMask=0077`, jotta palvelun luomat tiedostot (loki, kirjanpito, lukko, ehdotukset) eivat ole world-readable.

### 10. Profiilisuodatin (Matala)

- profiili.py:22-27: kieltosanat, sahkoposti, IPv4 ja henkilotunnus. Ei tunnista yleisia salaisuuskuvioita (esim. `ghp_...`, `AKIA...`, pitka heksa-/base64-merkkijono,
  `-----BEGIN`), IPv6:ta eika puhelinnumeroita. Profiili lahtee kolmannen osapuolen mallipalveluun (LiteLLM -> OpenRouter), joten vuoto on pysyva.
- Toisaalta sanarajoilla toimiva suodatin poistaa myos viattomia riveja (esim. "API-integraatiot", "key"), ja poisto nakyy vain rivinumerona; tama on tarkoituksellista, mutta
  sen kayttokokemus (varoitus lokiin, ei viestiin) kannattaa tarkistaa.
- Ehdotus: lisaa (a) entropia-/pituussaanto (>= 24 merkin yhtenainen [A-Za-z0-9_-]-jono), (b) PEM-otsikot, (c) tunnetut tokenien etuliitteet. Tiukentaa; ei loysta.

### 11. systemd-kovennus ja poistumiskoodi 2 (Matala)

- systemd/paivakatsaus.service:14-22 sisaltaa NoNewPrivileges, ProtectSystem=strict, ReadWritePaths, ProtectHome, PrivateTmp, PrivateDevices, ProtectKernelTunables,
  ProtectControlGroups, RestrictAddressFamilies. Puuttuvat: `CapabilityBoundingSet=` (tyhja), `SystemCallFilter=@system-service`, `SystemCallArchitectures=native`,
  `MemoryDenyWriteExecute=true`, `RestrictNamespaces=true`, `LockPersonality=true`, `ProtectKernelModules`, `ProtectClock`, `ProtectProc=invisible`, `ProcSubset=pid`,
  `UMask=0077`, `RestrictSUIDSGID=true`. (Tarkista kukin `systemd-analyze security paivakatsaus.service` -komennolla asennuksen jalkeen; yksittaiset valinnat voivat
  vaatia kokeilua, ei varma.)
- run.py:28, 208-213: argparse palauttaa kayttovirheessa poistumiskoodin 2, joka on samalla KULUKATTO. Ajastimen kayttaja ei sekoita sita, mutta kasin ajossa ja
  valvonnassa koodi 2 on monitulkintainen. Ehdotus: kayta kulukatolle toista koodia (esim. 3) tai erottele argparse-virhe (esim. 64).
- Yksikko kayttaa `/usr/bin/python3` ja `-B`: hyva (ei tavukoodiloukkua). Timer: kaksi OnCalendar-rivia ja Persistent=true ovat oikein, ja lauseke on verifioitu
  `systemd-analyze calendar`illa. Persistent-jalkikateinen ajo voi osua yohon (ks. kohta 1).

### 12. Ehdotustiedostojen kasittely (Matala)

- proposals.py:55-64 ja 131: `lstat` + `S_ISREG` tarkistaa tiedoston ennen luvun alkua, mutta `read_text` avaa polun uudelleen ja seuraa symlinkkia, jos se ehditaan vaihtaa
  (TOCTOU). Hyokkaaja tarvitsisi kirjoitusoikeuden hakemistoon (palvelukayttaja tai root), joten riski on pieni. Ehdotus: avaa `os.open(..., O_RDONLY | O_NOFOLLOW)` ja lue sen
  kautta.
- proposals.py:49 `_hakemisto` tekee `mkdir`:n myos silloin, kun `suunnittele` (dry-run --llm) kutsuu sita. Dry-runin pitaisi olla taysin kirjoittamaton; ehdotus: luo hakemisto vain
  kirjoituspolulla.
- run.py:171-178: jos `luo_ehdotukset` onnistuu osittain (esim. 1. tiedosto kirjoitettu, 2. ei) ja nostaa poikkeuksen, viestista jaa ehdotusosio pois ja jo luodut tiedostot
  jaavat nakymattomiksi PENDING-ehdotuksiksi 7 paivaksi. Ehdotus: palauta luodut tiedostot osittaisena tuloksena tai peru osittainen luonti.

### 13. Komentokasittelija (Info)

- proposals.py:262-287 on tarkoituksella kytkematon. Kytkettaessa: (a) tarkista myos lahettajan `from.id` ryhmachateissa (chat_id on ryhman tunnus, jolloin kuka tahansa jasen
  voisi hyvaksya; DEPLOY.md:n tulisi vaatia yksityischat), (b) pida `update_id`-offset pysyvasti (uudelleenajo ei saa kasitella samaa viestia kahdesti; hyvaksynta on
  idempotentti, mutta lokirivit eivat), (c) hiljainen `None` kaikissa virheissa (mukaan lukien lokivirhe, rivi 286) tarkoittaa, ettei Tony saa tietoa epaonnistuneesta
  hyvaksynnasta. Harkitse erillista virheilmoitusta vain omistajalle.
- `approve` kirjaa lokin ennen merkintaa (rivi 195) ja kirjaa epaonnistumisen (202); toimii hyvin. Hyvaksynta ei suorita mitaan (testattu aiemmin).

### 14. Muuta (Info)

- llm.py:25-26 kovakoodatut hinnat (0.30 / 1.20 USD/1M) voivat poiketa todellisesta hinnasta; kirjanpito ja LiteLLM:n oma kulu eroavat. Ehdotus: lukukelpoinen
  tarkistus kerran paivassa (esim. LiteLLM /user/info, vain luku) varoituksena, jos ero > 20 % (verkkokutsu, joten oma tehtavansa).
- llm.py:128-130 `pahin_hinta` arvioi 1 token / 2 merkkia; suomi on tyypillisesti 3-4 merkkia/token, joten arvio on konservatiivinen (oikein), mutta
  paivakatto 0.05 USD ja 3 kutsua tarkoittavat, etta arvio ei koskaan rajoita (arvio ~0.003 USD/kutsu).
- llm.py:297-298: `_paivita` nielee OSError:in; kirjanpito voi jaada pahimman tapauksen arvolle ilman signaalia lokiin. Ehdotus: palauta totuusarvo ja kirjaa lokiin
  `kirjanpito_paivitys=epaonnistui`.
- llm.py:153: `rakenna_viestit(None, ...)` muuntaisi profiilin merkkijonoksi "None". run.py estaa tilanteen (profiili_virhe -> llm_ohitettu), mutta suora kutsu ei. Ehdotus: nosta virhe tyhjalle profiilille.
- render.py:32 kayttaa `llm._siisti`-yksityisfunktiota; siirra jaettu siivous omaan moduuliin (esim. `siivous.py`) ja ota se kayttoon kaikissa kohdissa (kohta 2).
- Loki (paivakatsaus.log) kasvaa rajatta (noin 200 tavua/ajo, ei merkitysta nykyisella ajotiheydella); lisaa logrotate tai kokorajoitus, jos ajotiheys kasvaa.
- collectors.py:63 `_HTML_LOHKO` (`.*?`) voi olla neliollinen kymmenien tuhansien `<script`-esiintymien kanssa; syote on rajattu 20 000 tavuun, joten pahin tapaus on murto-osa sekunnista.

## 3. Mita tarkistin ja todettiin kunnossa

- Vastaanottaja: send.laheta ei ota chat_id-parametria; arvo tulee config.lue_asetukset():sta (send.py:115, 121). Testit varmistavat.
- Salaisuudet: poikkeukset sisaltavat vain tyypin nimen ja HTTP-koodin (llm.py:259,264; send.py:130-136); `from None` poistaa ketjun. Loki suodattaa sk-/Bearer/token=
  (run.py:30-42) eika sisalla sisaltoa. Asetukset-dataclassin `repr` piilottaa salaisuudet (config.py:59-65).
- Lukko: luodaan vasta onnistuneen lahetyksen jalkeen; ei voi tarkistaa/kirjoittaa -> ei lahetysta (send.py:43-72, 117-119). Lukko tarkistetaan jo ennen mallikutsua (run.py:98-108).
- Kulukirjanpito: varaus pahimman tapauksen hinnalla ennen kutsua, fail closed rikkinaisesta tiedostosta (llm.py:73-103, 243-249).
- Polut: sallilista + symlinkien hylkays collectorsissa, proposalsissa ja profiilissa (config.py:46-56, proposals.py:44-64, collectors.py:_sallittu_tiedosto).
- Atomiset kirjoitukset (tmp + os.replace) kaikissa tilatiedostoissa; lokit avataan `O_NOFOLLOW`.
- Prompt-injektio: data `<data>`-lohkoissa, tagit neutraloitu ja jaljelle jaavat `<`/`>` poistettu (collectors.py:58-70); mallin vastaus validoidaan tiukasti (llm.py:183-209).
- Ehdotusten hyvaksynta ei suorita mitaan; `approve` ja `kasittele_komento` eivat ole yhteydessa run.py:n ketjuun (testattu injektiotesteissa).
- Aikaraja ja koot: Telegram-viesti max 2000 merkkia (config.py), LLM-vastaus max 1 Mt, collector-lahteet max 20 000 tavua.

## 4. Testikattavuuden aukot (nimien ja muistin perusteella)

- Ei testia aikavyohykeraja-ajalle (22:30Z-23:59Z, DST) eika `TZ`-ymparistomuuttujalle (kohta 1).
- Ei rinnakkaisuustestia kirjanpidolle tai lahetyslukolle (kohdat 5 ja 8).
- Ei testia uudelleenohjaukselle (302 + Authorization) eika paljaille verkkotunnuksille/@-maininnoille mallin kentissa (kohdat 2 ja 3).
- Ei testia vanhan viestin numeroiden uudelleenkaytolle (kohta 6).
- Ei testia `systemd`-unitin kovennuksille (systemd-analyze security) eika DEPLOY-ohjeen komentojen kuivaajolle.

## 5. Ehdotettu jarjestys (jos Tony haluaa toteuttaa)

1. Kohta 2 (linkkisuodatin) ja 3 (ei uudelleenohjauksia): pienet, tiukentavat muutokset, joissa ei kosketa lakeja.
2. Kohta 4 (kirjanpitovirhe != kulukatto) ja 5 (lukitus): oikeellisuus; ei kosketa lakien arvoja.
3. Kohta 1 (yksi paivakasite): vaatii Tonyn luvan, koska uusi vakio tulee config.py:hin; tee yhdessa testien kanssa.
4. Kohta 6 (numerointi): vaatii spesifikaatiopaatoksen komennon muodosta; ennen botin pollauksen kytkemista.
5. Loput (oikeudet, kovennus, suodattimet): DEPLOY.md:n ja unit-tiedoston paivitys ennen ensimmaista asennusta.

## Korjaukset (tehtava F, 13.10.2026)

Lupa: vain config.PAIVA_TZ + config.paiva() ja systemd-koventaminen. Raja-arvoja ei muutettu. Jokainen korjaus tehtiin ensin punaisella testilla.

| # | Tila | Mita |
| --- | --- | --- |
| 1 | korjattu | Paiva yhteen paikkaan: config.paiva(); run, send, llm, proposals, collectors, profiili kayttavat sita (TZ-ymparistomuuttuja ei vaikuta) |
| 2 | korjattu | Kulukirjanpito fcntl.flock-lukon (kulu.json.lock) sisalla; tarkennus lukee kirjanpidon uudelleen; rinnakkaisprosessitesti |
| 3 | korjattu | LlmKirjanpitoVirhe: "kirjanpito rikki" (koodi 1, oma lukko `.ilmoitus`, ei lukitse paivaa) vs. kulukatto (koodi 2) |
| 4 | korjattu | llm.http_post ei seuraa uudelleenohjauksia eika kayta ymparistoproxya (testi paikallisella 302-palvelimella). send.py:ta ei muutettu |
| 5 | korjattu | Linkkisuodatin: paljaat verkkotunnukset, @-maininnat, sahkopostit, mailto:/tel:/tg:/javascript:, IP:t; tiedostonimet run.py -> run_py. Mallin kentissa ei linkkeja lainkaan (tiukempi kuin pyydetty "vain github.com"); collectorsin data-puoli ennallaan |
| 6 | korjattu | Ehdotusnumerot kasvavasta laskurista, ei kierratysta. Numerot loppuivat 99:aan -> tehtava G: ylaraja 9999 (ks. alla) |
| 7 | korjattu | Profiilisuodatin: sk-, ghp_ ym., Bearer, JWT, PEM, 40+ hex, satunnaiset jonot, 9+ numeron tunnisteet |
| 8 | korjattu | Kaikki 8 koventamista lisatty, ReadWritePaths kavennettu; verify ok, security 6.9 -> 3.6; testisarja ajettu kovennetussa systemd-run-ymparistossa (ohimeneva yksikko, ei asennusta) |
| 9 | korjattu | SendLukkoVirhe: loki `lukko_kirjoitus_epaonnistui`, koodi 3; argparse-kayttovirhe 64 (koodi 2 = vain kulukatto); lahetysjarjestys ennallaan; README dokumentoi |
| 10 | korjattu | DEPLOY.md: oikeudet kavennettu (profiili 750/640, ei a+w), LAN-http-huomautus, uudet koodit |
| 11 | tehty | Mutaatiotarkistus kopioissa /tmp/mutaatio (oikeaa koodia ei rikottu): 14 mutaatiota, 13 huomattiin heti. Selviytyja: collectors-data-tagien neutralointi pois (HTML-tagien poisto peitti sen) -> test_injection vahvistettu vaatimaan [data]/[/data]-merkinnat; sen jalkeen kaikki 14 punaisia |

Ehdotus (ei toteutettu), miten kirjanpidon poisto ei nollaisi kattoja: kirjoita ensikaytolla merkkitiedosto (esim. arkisto/.kulu-alustettu); jos merkki on mutta kulu.json puuttuu, kasittele tilanne kuten rikkinainen kirjanpito (fail closed). Pida lisaksi append-only kulu-loki, josta paivan/kuukauden summa voidaan laskea uudelleen.

Huomioita: dry-run-testaus kovennuksen alla kirjoitti yhden rivin oikeaan paivakatsaus.log-tiedostoon. Uusi UMask=0077 ja send.py:n uudelleenohjausten esto jai tekematta (ei luvassa/ei pyydetty).

### Tehtava G: ehdotusnumeroiden ylaraja 9999 (Tonyn nimenomainen lupa vain tahan)
- proposals.NUMERO_MAX 99 -> 9999; tiedostonimi-, otsikko- ja /hyvaksy-regexit hyvaksyvat 1-4 numeroa (ei etunollia, ei 0, ei 10000+, ei 5+ numeroa). Komento hyvaksyy edelleen yhden ehdotuksen kerrallaan.
- Muita rajoja ei muutettu (0.05 USD/pv, 2.00 USD/kk, 3 kutsua/pv, max_tokens 800, SALLITUT_POLUT).
- Testit: uusi tests/test_numerot_9999.py (12), vanhat 99-rajan testit paivitetty. Kaikkiaan 423 OK.

### Tehtava I: llm-virheiden diagnostiikka
- Lokiin tarkat koodit: llm_aikakatkaisu, llm_http_<koodi>, llm_yhteys, llm_vastaus_tyhja, llm_vastaus_katkaistu, llm_vastaus_ei_json, llm_skeema (llm_virhe = muu). Lisakentat: kesto_s, http, finish, tokenit. Ei sisaltoa, avainta eika URLia. Suljettu epaonnistuminen (varaus, kirjanpito, varaviesti, poistumiskoodi 1) ennallaan. Rajoja ei muutettu.
- Todennakoinen syy 60 s virheeseen ja ehdotus Tonylle: ks. keskustelun vastaus (aikakatkaisu 60 s tai max_tokens 800 voivat olla liian tiukat ajattelevalle mallille; muutos vaatii Tonyn luvan).
- Testit: tests/test_llm_diagnostiikka.py (17), yhteensa 440 OK.

### Tehtava J: MAX_TOKENS 800 -> 2000 (Tonyn nimenomainen lupa vain tahan)
- config.MAX_TOKENS 2000; muita kovakoodattuja 800-arvoja ei ollut koodissa (llm.py lukee config.MAX_TOKENS: pyynto ja pahin_hinta). Dokumentit (README, DEPLOY.md) ja testit paivitetty.
- Pahimman tapauksen varaus per kutsu: tyhja syote 0.00243 USD (100 tok input + 2000 tok output), suurin syote (40000 tavua) 0.00843 USD; ennen 0.00096 USD ulostulolle. 3 kutsua pahimmalla hinnalla 0.0253 USD < 0.05 USD/pv.
- Muita rajoja ei muutettu (0.05 USD/pv, 2.00 USD/kk, 3 kutsua/pv, AIKAKATKAISU 60 s, SALLITUT_POLUT). Aikakatkaisu 60 s voi edelleen olla liian tiukka (ks. Tehtava I); muutos vaatii luvan.
- Testit: uusi tests/test_max_tokens_2000.py (6), yhteensa 446 OK.

### Tehtava K: LLM-aikakatkaisu 60 s -> 120 s (Tonyn nimenomainen lupa vain tahan)
- llm.AIKAKATKAISU 120 (ainoa kayttopaikka: llm.http_post). send.py:n oma 15 s aikakatkaisu ennallaan. Ei automaattisia uusintayrityksia (testi: yksi kutsu, koodi llm_aikakatkaisu).
- Aikaraja on odotus per soketti-operaatio. Tyypillinen pahin tapaus: yhteys + yksi 120 s odotus + Telegram (15 s) ~ 140 s < systemd TimeoutStartSec=300 (service-tiedostoa ei muutettu). Hidas tihkuva vastaus voisi teoriassa ylittaa 300 s; silloin systemd katkaisee ajon (fail closed, varaus jaa kirjanpitoon).
- Muita rajoja ei muutettu (0.05 USD/pv, 2.00 USD/kk, 3 kutsua/pv, MAX_TOKENS 2000, SALLITUT_POLUT).
- Testit: uusi tests/test_aikakatkaisu_120.py (4), yhteensa 450 OK.

### Tehtava M: Telegram-komentokasittelija (komennot.py)
- Uudet: komennot.py, systemd/paivakatsaus-komennot.service+timer (ei asennettu), tests/test_komennot.py (47). Olemassa olevia rajoja ja send.py:ta/proposals.py:ta ei muutettu; proposals.kasittele_komento kaytossa.
- Turvapaatokset: (1) chat.id JA from.id kokonaislukuina = TELEGRAM_CHAT_ID, private, ei botti, ei edelleenlahetetty, vain message; vieraille ei vastata. (2) Vain /hyvaksy N (1-4 numeroa) ja /lista; tekstiraja 32 merkkia, fullmatch. (3) At-most-once: offset tallennetaan atomisesti ENNEN kasittelya; keskeytys voi hukata komennon mutta ei tuplaa sita; tallennusvirhe = ei kasittelya. (4) Rikkinainen/symlink-offset = fail closed; ensiajo vain alustaa offsetin. (5) https://api.telegram.org -rajaus koodissa, ei uudelleenohjauksia, ei proxya, aikakatkaisu 15 s, poikkeuksista vain tyyppi; token ei lokiin. (6) flock estaa rinnakkaisajon. (7) Vastaus send.laheta():lla lukkonimella k<update_id> (ei kosketa paivan .sent-lukkoa). (8) Palvelu: sama koventaminen kuin paivakatsaus.service, ReadWritePaths vain arkisto, ehdotukset, loki; TimeoutStartSec=120.
- Mutaatiotarkistus (/tmp/mutaatio_m, kopiot): 20 mutaatiota (omistajatarkistukset, numerorajat, forward/private/botti, offsetin fail closed ja tallennusjarjestys, osoiterajaus, uudelleenohjaus, tokenin vuoto, flock, limit, allowed_updates, id-tyypit, pituusraja). Ensimmaisella kierroksella 3 selviytyjaa (uudelleenohjaus: feikki ei seurannut GET:ia; totuusarvo-id; pituusraja) -> testit vahvistettu, jonka jalkeen kaikki 20 punaisia.
- Tonylle jai: asennus ja enable (DEPLOY.md osio 10), snapshot, webhook-tarkistus.

### Tehtava N: MAX_TOKENS 2000 -> 3000 (Tonyn nimenomainen lupa vain tahan)
- Syy: ajo 14.10.2026 klo 09:37 katkesi (finish=length, virhekoodi llm_vastaus_katkaistu), vastaus ylitti 2000 tokenia.
- config.MAX_TOKENS 3000; llm.py lukee arvon configista (pyynto ja pahin_hinta), joten koodia ei tarvinnut muuttaa. Paivitetty README, DEPLOY.md ja testit (test_max_tokens_2000.py -> test_max_tokens_3000.py, test_config, test_llm, test_aikakatkaisu_120). VIESTI_MAX_MERKKEJA = 2000 (Telegram) on eri raja eika muutu.
- Pahimman tapauksen varaus per kutsu: tyhja syote 0.00363 USD, suurin syote 0.00963 USD (ennen 0.00243 / 0.00843). 3 kutsua pahimmalla hinnalla 0.0289 USD < 0.05 USD/pv.
- Muita rajoja ei muutettu (0.05 USD/pv, 2.00 USD/kk, 3 kutsua/pv, AIKAKATKAISU 120 s, SALLITUT_POLUT). Testit: 497 OK.
