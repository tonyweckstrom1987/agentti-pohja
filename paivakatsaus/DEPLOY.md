# paivakatsaus - kayttoonotto CT115:ssa

Tama on ohje Tonylle. Mitaan tassa ei ole asennettu tai ajettu: komennot ajaa Tony itse. Unit-tiedostot ovat valmiina
hakemistossa `systemd/` (paivakatsaus.service ja paivakatsaus.timer). Kaikki Python-ajot `python3 -B`.

Mita ketju tekee (run.py): profiili -> collectors (ideat, trendit) -> llm (deepseek-flash) -> render -> proposals -> send.

| Tila | Komento | Malli | Lahetys | Ehdotustiedostot | Lukko |
| --- | --- | --- | --- | --- | --- |
| dry-run (oletus) | `run.py` | ei | ei | ei | ei |
| llm | `run.py --llm` | kylla (kuluu kulukattoa) | ei (tulostaa) | ei (vain numerosuunnitelma) | ei |
| send | `run.py --send` | kylla | kylla | kylla | kylla (onnistuneen lahetyksen jalkeen) |

Poistumiskoodit: 0 ok, 1 virhe, 2 kulukatto. Virhe collectorissa tai mallissa lahettaa varaviestin "Katsaus ilman
tiivistysta" ja palauttaa 1. Kulukatto lahettaa lyhyen ilmoituksen ja palauttaa 2.

## 0. Ennen aloitusta (Tony, Proxmox-hostilta)

    pct snapshot 115 ennen-paivakatsaus
    pct listsnapshot 115

## 1. Palvelukayttaja ilman sudoa

    adduser --system --group --no-create-home --shell /usr/sbin/nologin paivakatsaus
    id paivakatsaus                       # ei ryhmaa sudo/wheel
    sudo -l -U paivakatsaus               # "User paivakatsaus is not allowed to run sudo"

Oikeudet: koodi ja lait (config.py jne.) jaavat root-omisteisiksi ja vain luettaviksi, joten palvelu ei voi muuttaa
saantojaan. Kirjoitettavia ovat vain datahakemistot:

    chown -R root:root /opt/agentscope/paivakatsaus
    chmod 755 /opt/agentscope/paivakatsaus
    chown -R paivakatsaus:paivakatsaus /opt/agentscope/paivakatsaus/arkisto /opt/agentscope/paivakatsaus/ehdotukset
    chmod 750 /opt/agentscope/paivakatsaus/arkisto /opt/agentscope/paivakatsaus/ehdotukset
    touch /opt/agentscope/paivakatsaus/paivakatsaus.log
    chown paivakatsaus:paivakatsaus /opt/agentscope/paivakatsaus/paivakatsaus.log
    chmod 640 /opt/agentscope/paivakatsaus/paivakatsaus.log
    chown root:paivakatsaus /opt/agentscope/paivakatsaus/profiili /opt/agentscope/paivakatsaus/profiili/tony_profiili.md
    chmod 750 /opt/agentscope/paivakatsaus/profiili
    chmod 640 /opt/agentscope/paivakatsaus/profiili/tony_profiili.md

Tarkistus: mikaan ei saa olla kaikille tai ryhmalle kirjoitettavaa (ei 777, ei a+w): `find /opt/agentscope/paivakatsaus -perm /022 -not -type l`
ei saa tulostaa mitaan. Profiili (henkilokohtainen) ei ole world-readable: vain root ja palvelukayttajan ryhma lukevat sen.

(Pelkka `chown -R paivakatsaus` koko kansiolle toimisi myos, mutta silloin palvelu voisi kirjoittaa omaan koodiinsa.)
Palvelu lukee lisaksi /opt/agentscope/ideat ja /opt/agentscope/trendit/out (molemmat world-readable); niita ei muuteta.

## 2. /etc/paivakatsaus.env (600, Tony kirjoittaa arvot itse)

Luo tiedosto editorilla (esim. `umask 077; nano /etc/paivakatsaus.env`) ja kirjoita siihen:

    TELEGRAM_TOKEN=<botin token>
    TELEGRAM_CHAT_ID=<oma numeerinen chat-id>
    PROFIILI_POLKU=/opt/agentscope/paivakatsaus/profiili/tony_profiili.md
    LLM_BASE_URL=http://<litellm-osoite>:4000/v1
    LLM_API_KEY=<LiteLLM-avain>

Sitten:

    chown root:root /etc/paivakatsaus.env
    chmod 600 /etc/paivakatsaus.env

Saannot:
- Avaimet ja tokenin kirjoittaa vain Tony. Ala liita niita keskusteluun tai komentoriville, ja ala `cat`-tulosta tiedostoa.
- systemd lukee tiedoston rootina ennen kuin palvelu vaihtaa kayttajaksi `paivakatsaus`; kayttaja ei itse voi lukea sita.
- Suositus: tee paivakatsaukselle oma LiteLLM-avain omalla budjettirajalla (LiteLLM:n tarkka hallinta on ei varma tassa
  ohjeessa; tarkista se LiteLLM:n omasta kayttoliittymasta).
- LLM_BASE_URL on LAN-http (ei salattu): API-avain kulkee LAN-verkossa selkotekstina, joten kayta avainta VAIN taman palvelun LiteLLM-kutsuihin
  (oma avain budjettirajalla, ei muualla kaytossa). Koodi ei seuraa uudelleenohjauksia eika kayta ymparistoproxya.
- PROFIILI_POLKUn pitaa osoittaa hakemistoon, joka on config.SALLITUT_POLUT-listalla (nyt: .../paivakatsaus/profiili).

## 3. Unit-tiedostot (asennus Tonylle, ei viela enablea)

    cp /opt/agentscope/paivakatsaus/systemd/paivakatsaus.service /etc/systemd/system/
    cp /opt/agentscope/paivakatsaus/systemd/paivakatsaus.timer /etc/systemd/system/
    systemctl daemon-reload

Service: Type=oneshot, User=paivakatsaus, EnvironmentFile=/etc/paivakatsaus.env, ExecStart=`/usr/bin/python3 -B .../run.py --send`,
NoNewPrivileges=true, ProtectSystem=strict, ReadWritePaths vain arkisto/, ehdotukset/ ja paivakatsaus.log (lokitiedosto on luotava ennen kayttoa), ProtectHome=true, PrivateTmp=true
ja lisakovennukset (ProtectClock, ProtectHostname, LockPersonality, RestrictRealtime, RestrictNamespaces, SystemCallArchitectures=native, MemoryDenyWriteExecute, tyhja CapabilityBoundingSet; `systemd-analyze security --offline=true` antaa 3.6 OK) ja (RestrictAddressFamilies sallii myos AF_UNIX nimipalvelua varten; jos nimihaku ei toimi, tarkista tama).

Timer: `OnCalendar=Tue..Fri *-*-* 07:30:00 Europe/Helsinki` ja `OnCalendar=Mon *-*-* 08:30:00 Europe/Helsinki`,
Persistent=true. Persistent voi ajaa myohastyneen ajon kayton palattua; samana paivana tuplalahetyksen estaa lukko.

## 4. Tarkistukset ennen kayttoa

    systemd-analyze calendar "Tue..Fri *-*-* 07:30:00 Europe/Helsinki"
    systemd-analyze calendar "Mon *-*-* 08:30:00 Europe/Helsinki"
    systemd-analyze verify /etc/systemd/system/paivakatsaus.service /etc/systemd/system/paivakatsaus.timer

Odotus: "Normalized form" sama kuin annettu, seuraava ajo ma 08:30 tai ti-pe 07:30 Helsingin aikaa (EET/EEST).
(`calendar`-komento on ajettu ja toimii tassa jarjestelmassa, systemd 257.)

## 5. Ensiajo

Aja ensin ilman salaisuuksia ja ilman mallia (dry-run), sitten malli ilman lahetysta, vasta lopuksi lahetys.
Kayta `systemd-run`, jotta ymparistotiedosto ei nay komentorivilla ja kovennukset ovat samat:

    # 5.1 dry-run (ei mallia, ei kuluja, ei lahetysta)
    systemd-run --wait --pipe --collect -p User=paivakatsaus -p WorkingDirectory=/opt/agentscope/paivakatsaus \
      -p NoNewPrivileges=true -p ProtectSystem=strict -p ReadWritePaths=/opt/agentscope/paivakatsaus \
      /usr/bin/python3 -B /opt/agentscope/paivakatsaus/run.py

    # 5.2 oikea malli, tulostus (ei lahetysta, ei ehdotustiedostoja)
    systemd-run --wait --pipe --collect -p User=paivakatsaus -p WorkingDirectory=/opt/agentscope/paivakatsaus \
      -p EnvironmentFile=/etc/paivakatsaus.env \
      -p NoNewPrivileges=true -p ProtectSystem=strict -p ReadWritePaths=/opt/agentscope/paivakatsaus \
      /usr/bin/python3 -B /opt/agentscope/paivakatsaus/run.py --llm

    # 5.3 oikea lahetys (luo ehdotukset, lahettaa Telegramiin, kirjoittaa lukon)
    systemctl start paivakatsaus.service

Tarkista jokaisen vaiheen jalkeen:
- Viesti: alkaa `Paivakatsaus <ma|ti|ke|to|pe|la|su> pp.kk.vvvv`, noin 900-1400 merkkia, ei linkkeja, osiot TOP 3 / UUTTA /
  EHDOTUS / Tila.
- Loki: `tail -n 3 /opt/agentscope/paivakatsaus/paivakatsaus.log` - rivilla tila, tokenit, kulut ja virhekoodi, ei sisaltoa.
- Kulukirjanpito: `cat /opt/agentscope/paivakatsaus/arkisto/kulu.json` (paiva- ja kuukausi-USD, kutsut). Katot: 0.05 USD/pv,
  2.00 USD/kk, 3 kutsua/pv.
- Lukko lahetyksen jalkeen: `ls /opt/agentscope/paivakatsaus/arkisto/` nayttaa `YYYY-MM-DD.sent`.
- Ehdotukset: `ls /opt/agentscope/paivakatsaus/ehdotukset/` nayttaa `PENDING-YYYY-MM-DD-N.md`; viestin `/hyvaksy n` -numerot
  vastaavat tiedostojen N-arvoja.
- Lokit ilman salaisuuksia: `journalctl -u paivakatsaus -n 30 --no-pager`.

Vasta kun 5.3 onnistui ja viesti on hyva, kayta ajastin:

    systemctl enable --now paivakatsaus.timer
    systemctl list-timers paivakatsaus.timer

## 6. Huomioita

- Samana paivana toinen `--send` ei tee mitaan: lukko `arkisto/YYYY-MM-DD.sent` estaa sen ENNEN mallikutsua (ei kuluja).
  Uudelleenlahetys on Tonyn paatos: siirra lukko pois (`mv ...sent ...sent.bak`) ja aja uudestaan.
- Jos kulukatto tai kulukirjanpito esti mallin, lahtee lyhyt ilmoitus "kulukatto" (koodi 2) ja lukko luodaan; sama paiva
  ei lahetetta enaa. Rikkinainen `arkisto/kulu.json` estaa mallin (fail closed). Ala poista tai nollaa sita kevyesti: se
  nollaisi myos kulukatot. Nollaus on Tonyn tietoinen paatos.
- `/hyvaksy n` -komento: viestissa ohjeistetaan vastaamaan `/hyvaksy n`, mutta kasittelija `proposals.kasittele_komento`
  EI ole kytketty botin pollaukseen. Vastaaminen ei viela tee mitaan. Hyvaksynta kytketaan erikseen (esim. oma pollaaja
  tai `hyvaksy.py`-integraatio). Hyvaksyminen vain merkitsee tilan APPROVED eika suorita mitaan. Yli 7 pv vanhat
  avoimet ehdotukset merkitaan EXPIRED.
- Lait ovat `config.py`ssa (kulukatot, kutsuraja, malli, max_tokens, viestin katto, sallitut polut). Niita ei muuteta ilman
  Tonyn nimenomaista lupaa; palvelu ei voi kirjoittaa niihin (root-omisteinen koodi).

## 7. Vianetsinta

Ajon tilan nakee lokin viimeiselta rivilta (`virhekoodi=`; mallikutsun jalkeen myos `kesto_s=`, `http=`, `finish=` ja `tokenit=`) ja stderr:sta (journalctl). Virheista kirjataan vain koodi.

| virhekoodi | Merkitys | Toimi |
| --- | --- | --- |
| `asetus` (koodi 1) | ymparistomuuttuja puuttuu (nimi nakyy stderrissa) | tarkista /etc/paivakatsaus.env (vain nimet; arvoja ei tulosteta) |
| `profiili_virhe` | profiili puuttuu, ei sallitulla polulla, liian suuri tai osio/kentta puuttuu | tarkista PROFIILI_POLKU ja profiilin osiot; varaviesti lahtee |
| `collector_virhe` | ideat tai trendit ei luettavissa | tarkista oikeudet /opt/agentscope/ideat ja trendit/out; varaviesti lahtee |
| `llm_aikakatkaisu` | mallikutsu ei saanut vastausta 120 s sisalla (llm.AIKAKATKAISU on odotus per soketti-operaatio, ei streamausta; ei automaattisia uusintayrityksia) | lokin `kesto_s`; tarkista LiteLLM/malli (CT111), ks. KATSELMOINTI.md osiot Tehtava I ja K |
| `llm_http_<koodi>` | LiteLLM/malli vastasi HTTP-virheella (lokissa `http=`) | 401/403 avain, 404 mallin nimi, 429 raja, 5xx palvelin; kutsu kirjattiin kuluihin |
| `llm_yhteys` | yhteys epaonnistui (osoite, verkko, palvelu alhaalla) | tarkista LLM_BASE_URL ja CT111 |
| `llm_vastaus_tyhja` | vastaus ilman sisaltoa | lokin `tokenit` ja `finish` kertovat lisaa |
| `llm_vastaus_katkaistu` | finish_reason=length: max_tokens (3000) tuli vastaan | ks. KATSELMOINTI.md osio Tehtava I ja J; rajaa ei muuteta ilman Tonyn lupaa |
| `llm_vastaus_ei_json` | HTTP-runko tai mallin sisalto ei ole JSON:ia | varaviesti lahti; yrita myohemmin |
| `llm_skeema` | JSON, mutta rakenne tai kentat vaarin (top3/uutta/ehdotukset) | varaviesti lahti |
| `llm_virhe` | muu odottamaton kutsuvirhe | aja `--llm` kasin ja katso stderr |
| `kulukatto` (koodi 2) | paivan/kuukauden katto, 3 kutsun raja tai kirjanpito ei kayttokelpoinen | odota seuraavaa paivaa/kuukautta; tarkista `arkisto/kulu.json` |
| `lukko_virhe` | lukkoa ei voi tarkistaa/kirjoittaa | tarkista `arkisto/`-hakemiston oikeudet (omistaja paivakatsaus) |
| `laheta_estetty` / `laheta_virhe` | Telegram-lahetys epaonnistui tai viesti ei kelvannut | tarkista token/chat-id; lukkoa ei luotu, uusi yritys sallittu |
| `ehdotukset_virhe` | ehdotustiedostojen luonti epaonnistui | tarkista `ehdotukset/`-oikeudet; viesti lahti ilman ehdotusosiota |
| `odottamaton_<Tyyppi>` | ohjelmavirhe | aja `--llm` kasin ja katso stderr; tyypin nimi kertoo luokan |

Muuta:
- Timer ei laukea: `systemctl list-timers`, `systemctl status paivakatsaus.timer`, `journalctl -u paivakatsaus`.
- Oikeusvirhe lokiin kirjoituksessa: "Lokia ei voitu kirjoittaa" - tarkista paivakatsaus.log:n omistaja.
- Testit: `cd /opt/agentscope/paivakatsaus && python3 -B -m unittest discover -s tests` (kaikki mockattu).

## 8. Pysaytys ja palautus

Pysayta ajastus ja ajo:

    systemctl disable --now paivakatsaus.timer
    systemctl stop paivakatsaus.service

Poista unitit kaytosta (Tonyn paatos):

    rm /etc/systemd/system/paivakatsaus.service /etc/systemd/system/paivakatsaus.timer
    systemctl daemon-reload

Palauta kontti ennen kayttoonottoa (koko CT115, myos muut sen jalkeen tehdyt muutokset):

    pct rollback 115 ennen-paivakatsaus

Peru avaimet, jos epailet vuotoa: uusi bottitoken (BotFather `/revoke`), uusi LiteLLM-avain, ja paivita /etc/paivakatsaus.env.
Palvelukayttajan voi poistaa komennolla `deluser --system paivakatsaus` (vasta pysayttamisen jalkeen).

## 9. Muutokset korjauskierroksen jalkeen (katso KATSELMOINTI.md, osio Korjaukset)
- Poistumiskoodit: 0 ok, 1 virhe, 2 kulukatto, 3 viesti lahetettiin mutta lukkoa ei voitu kirjoittaa (luo `arkisto/YYYY-MM-DD.sent` kasin), 64 kayttovirhe.
- Rikkinainen `arkisto/kulu.json` antaa virhekoodin `kirjanpito_rikki` (koodi 1, ilmoitus "kirjanpito rikki", ei lukitse paivaa), ei `kulukatto`.
- Ehdotusnumerot kasvavat (`ehdotukset/numerolaskuri.txt`) eika niita kierrateta; kun 9999 on kaytetty, uusia ei luoda ennen Tonyn paatosta.
- Paiva lasketaan aina Europe/Helsinki-ajassa (config.PAIVA_TZ).

## 10. Telegram-komennot (/hyvaksy N, /lista) - asennus VASTA kun paivakatsaus on ajettu onnistuneesti (kohta 5.3)

Mitaan ei ole asennettu. Moduuli `komennot.py` ajetaan oneshot-palveluna 2 min valein (ei pysyvaa daemonia). Se hakee getUpdates
(timeout 0, limit 20), tallentaa offsetin (`arkisto/update_offset.txt`) ENNEN komentojen kasittelya (at-most-once) ja vastaa Tonylle
(send.laheta, vastaanottaja aina TELEGRAM_CHAT_ID). Hyvaksy = vain merkinta APPROVED; mitaan ei suoriteta.

Turvasaannot: vain viestit, joissa chat.id JA from.id = TELEGRAM_CHAT_ID (yksityisviesti, ei botti, ei edelleenlahetetty); vain `/hyvaksy N`
(N 1-4 numeroa) ja `/lista`; kaikki muu ohitetaan hiljaa. Rikkinainen offset tai offsetin tallennusvirhe = ei kasittelya (fail closed).
Ensiajo vain alustaa offsetin eika kasittele vanhoja viesteja: lahetettyja komentoja ei tarvitse odottaa, mutta ensimmaisena kaynnistysvuorona
mahdollinen vanha `/hyvaksy` ohitetaan - laheta komento uudelleen alustuksen jalkeen. Lokiin kirjataan vain tapahtumatyyppi ja kesto.

    # 10.1 snapshot (hostilta, Tony)
    pct snapshot 115 ennen-komennot

    # 10.2 tarkistus ennen asennusta
    cd /opt/agentscope/paivakatsaus && python3 -B -m unittest discover -s tests
    systemd-analyze verify systemd/paivakatsaus-komennot.service systemd/paivakatsaus-komennot.timer

    # 10.3 yksi kasin ajo ymparistotiedostolla (ensiajo: alustaa offsetin; vastaus "tapahtuma=alustus" lokiin)
    systemd-run --wait --pipe --collect -p User=paivakatsaus -p WorkingDirectory=/opt/agentscope/paivakatsaus \
      -p EnvironmentFile=/etc/paivakatsaus.env -p NoNewPrivileges=true -p ProtectSystem=strict \
      -p ReadWritePaths=/opt/agentscope/paivakatsaus /usr/bin/python3 -B /opt/agentscope/paivakatsaus/komennot.py
    tail -n 2 /opt/agentscope/paivakatsaus/paivakatsaus.log ; cat /opt/agentscope/paivakatsaus/arkisto/update_offset.txt

    # 10.4 asennus ja kaynnistys
    cp /opt/agentscope/paivakatsaus/systemd/paivakatsaus-komennot.service /opt/agentscope/paivakatsaus/systemd/paivakatsaus-komennot.timer /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable --now paivakatsaus-komennot.timer
    systemctl list-timers paivakatsaus-komennot.timer

    # 10.5 kokeile: laheta botille Telegramissa `/lista`, odota enintaan 2 min; tarkista vastaus ja lokirivi
    tail -n 3 /opt/agentscope/paivakatsaus/paivakatsaus.log

Pysaytys: `systemctl disable --now paivakatsaus-komennot.timer`. Poistuminen: poista unit-tiedostot ja `systemctl daemon-reload`.
Lokin `tapahtuma=`-arvot: ok, tyhja, alustus, lukko_varattu (ok); asetus_virhe, offset_virhe, haku_virhe, lahetys_virhe, lukko_virhe,
odottamaton_<Tyyppi> (virhe, koodi 1). Lahetysvirheessa komento on jo kasitelty (offset edennyt), vain vastaus puuttuu.
Huom: ajastin kayttaa samaa getUpdates-jonoa; jos botilla on webhook asetettu, getUpdates epaonnistuu (haku_virhe).

## 11. EN TIEDA -tulos (ei_tietoa)
- Mallin vastaukseen kuuluu valinnainen kentta `ei_tietoa` (merkkijono, enintaan `config.EI_TIETOA_MAX` = 200 merkkia siivouksen jalkeen; siivous kuten muu mallin teksti: HTML, linkit ja rivinvaihdot pois). Katsaukseen tulee silloin oma rivi `Ei tietoa: ...` (UUTTA-osion jalkeen, ennen ehdotuksia). Rivi sailyy viestin lyhennyksessa; ehdotukset ja uutta-rivit lyhennetaan ensin.
- Tyhja `uutta`- ja `ehdotukset`-lista seka `ei_tietoa` ovat kelvollisia tuloksia: ei virhetta, ei uusintayritysta, ei lisakutsua, ei ylimaaraista kulua (kulu lasketaan tokeneista kuten ennen; kutsurajat ja kulukatot ennallaan). `top3` vaatii edelleen tasan 3 asiaa.
- Prompti: jos data ei riita tai malli ei ole varma, se sanoo sen kentassa `ei_tietoa` eika arvaa; se ei keksi lahteita, lainauksia, numeroita tai linkkeja.
- Virheet: liian pitka (siivouksen jalkeen yli 200 merkkia) tai muu kuin merkkijono `ei_tietoa` on skeemavirhe (`llm_skeema`, varaviesti, paluukoodi 1, kuten muukin virheellinen vastaus). Tyhja tai pelkaksi linkiksi/HTML:ksi siivoutuva `ei_tietoa` hyvaksytaan ja jatetaan pois (ei rivia). Virhekoodit (`llm_*`) ovat ennallaan; mitaan ei asenneta tuotantoon tassa muutoksessa.

## 12. Tilannekuva-rivi (B-korjaus, 16.10.2026)
- collectors.keraa_ideat lisaa jokaisen ideat-tiedoston alkuun rivin `[tilannekuva: PVM, ika N pv]` (PVM = tiedoston paiva, ika = paivia tanaan asti).
- Prompti (llm.TILANNEKUVA_VANHA_PV = 2): yli 2 pv vanhaa tilannekuvaa ei esiteta repojen nykytilana. Tama on vain ohje mallille, ei koodin tarkistus.
- Ei uusia lahteita, polkuja, verkkoa tai rajamuutoksia. Aitoa tuoreutta varten tarvitaan elava GitHub-luku (vaihtoehto A, vaatii luvan).

## 13. Postilaatikko (toisen agentin ehdotukset, vain luku)
- Hakemisto `/var/lib/agentti/ehdotus-posti` (`config.POSTILAATIKKO`; env `PAIVAKATSAUS_POSTI` voi ylikirjoittaa vain `config.SALLITUT_LUKUPOLUT`-listan sisalle, muuten postia ei lueta ilman virhetta). Lista on erillinen `SALLITUT_POLUT`-listasta: postilaatikkoon ei koskaan kirjoiteta, poisteta eika muuteta mitaan.
- Tiedosto: `ideapankki-YYYY-MM-DD-<8 hex>.txt`, tavallinen tiedosto (ei symlink), max 1024 tavua, UTF-8, yksi rivi, nimen paiva 0-3 pv vanha, max 5 tiedostoa/ajo. Teksti siivotaan kuten mallin ehdotus (140 merkkia, ei HTML:aa/linkkeja/komentoja) ja menee PENDING-ehdotukseksi; sita ei anneta mallille.
- Jo avoinna tai hyvaksytty sama teksti ohitetaan (tiedosto on voimassa 3 pv). Puuttuva kansio tai lukuoikeus -> ohitetaan hiljaa. Palvelun kayttajan (`paivakatsaus`) pitaa saada lukea hakemisto ja tiedostot; hakemistoa ei luoda tassa. Yksikkotiedostoihin ei tehty muutoksia.
- Viestissa nakyy enintaan 3 ehdotusta (`llm.EHDOTUKSIA_MAX`); loput ovat `/lista`-komennolla.
