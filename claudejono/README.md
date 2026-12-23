# Claude-jono

Pilvi-Claude ei pääse Tailscale-verkkoon, mutta molemmat pääsevät GitHubiin. Siksi tehtävät kulkevat docs-repon (`agenttifirma-docs`) kautta:

1. Pilvi-Claude kirjoittaa tehtävän `claude-jono/tehtavat/YYYY-MM-DD-NN-nimi.md`.
2. CT115:n ajastin (10 min edellisen ajon päättymisestä) ajaa `python3 -m claudejono ajo`: hakee repon, ottaa vanhimman tehtävän ilman tulosta, ajaa `claude -p` (tilaus), kirjoittaa `claude-jono/tulokset/<sama nimi>.md` ja pushaa vain sen. Yhteenveto Telegramiin, jos `/etc/yojono/telegram.env` on olemassa.
3. Pilvi-Claude lukee tulokset ja kirjoittaa seuraavat tehtävät (ajastettu tehtävä 3×/vrk).
4. **Itsesuunnittelu** (Tony hyväksyi 30.10.2026): kun jono on tyhjä, CT115:n Claude ehdottaa jatkotehtävät (`suunnittelu.md`). Ajuri nimeää ne `<pvm>-NN-auto-<nimi>.md`, rajaa enintään 2 / ajo ja 60 / vrk (`AUTO_MAX_PAIVA`, Tonyn päätös A1008 18.11.2026, koodissa) ja kirjaa Tonyn päätettävät `claude-jono/tonylle.md`:hen. Pois päältä: `Environment=CLAUDEJONO_ITSESUUNNITTELU=0`. Tyhjän kierroksen jälkeen suunnittelu pitää tauon (oletus 3 h, `CLAUDEJONO_SUUNNITTELU_TAUKO_S`), ellei uusi tulos ole tullut.

Rajat (Tony hyväksyi 30.10.2026, doc 71): PR-taso, ei mergeä, ei katto-/oikeusmuutoksia, ei salaisuuksia, ei poistoja. Kehote: `kehote.md`. Ajuri committaa vain tulostiedostot, `-auto-`-tehtävät ja `tonylle.md`:n (testattu).

## Itsekehittyvä silmukka (Tonyn linjaus 2.11.2026 klo 16.10)

Kolme osaa, joiden koodi on `silmukka.py` ja `laatu.py`. Ne eivät muuta kulukattoja, oikeuksia eivätkä polkurajoja (`AUTO_MAX_PAIVA`, `AUTO_PER_AJO`, `sallittu_polku` ovat ennallaan).

1. **Jono ei tyhjene.** Kun avoimia tehtäviä on alle 5 (`silmukka.AVOIMIA_ALARAJA`), ajuri kutsuu itsesuunnittelua jo ennen kuin jono on tyhjä, ja ajaa silti vuorossa olevan tehtävän. Suunnittelun kaatuminen ei estä tehtävää. Suunnittelija kirjoittaa pisteytetyt tehtävät (`Pisteet:`- ja `Suunta:`-rivi). **Porttitarkistin** hylkää tehtävän, jos rivit puuttuvat. Tarkistin ohjaa tehtävän Tonyn sunnuntaiehdotuksiin (`tonylle.md`, rivi alkaa `Sunnuntaiehdotus (syy)`), jos se koskee julkaisua, rahaa, oikeuksia, kulukattoja, ajastuksia tai uutta suuntaa. Tarkistin on karkea sanalista, ja kieltolauseet ("ei saa muuttaa kattoja") ohitetaan. Se on lisävartija, ei ainoa raja: tehtävän suorittajaa sitovat silti kehotteen rajat ja ajurin polkuraja.
2. **Viikoittainen optimointikierros.** Pohja `toistuvat/optimointi.md` (tehtävä 43). Ajuri luo siitä tehtävän `<pvm>-NN-auto-optimointi.md`, kun edellisestä on 7 päivää eikä edellinen odota ajoa. Luonti ei tarvitse uutta ajastinta: se tapahtuu `claude-jono.service`-ajon alussa. Tehtävä kuuluu itse keksittyjen tehtävien päivärajaan.
3. **Päivittäinen laatuotos.** `python3 -m claudejono laatu` valitsee 2–3 satunnaista eilistä tulosta. Eri `claude -p` -istunto tarkistaa ne lähteitä vasten työkaluilla `Read`, `Grep` ja `Glob` (`--tools`, `--no-session-persistence`). Tulos kirjataan tiedostoon `$CLAUDEJONO_TYOHAK/laatu-tila.json` (ei docs-repoon). Vakava virhe vaatii todisteen (lähteen polku ja lainaus), muuten se lasketaan lieväksi. `python3 -m claudejono mittari` tulostaa aamukoosteen mittaririvin: otoksen tulos, hyväksytyt ja hylätyt PR:t, uudet virhelokimerkinnät ja puuttuvat "Todennettu käytössä" -rivit.
4. **Pysäytysehto.** Jos laatuotos löytää vakavan virheen kahtena kalenteripäivänä peräkkäin, itsesuunnittelu ja toistuvat tehtävät pysähtyvät ja Telegramiin lähtee `HALYTYS`-viesti. Pysäytys poistuu vain komennolla `python3 -m claudejono vapauta`. Jo jonossa olevat tehtävät ajetaan edelleen.

**Käyttöönotto (Tony, ajastinmuutos):** kopioi `systemd/claude-laatu.service.mall` ja `claude-laatu.timer.mall` hakemistoon `/etc/systemd/system/` ilman `.mall`-päätettä, aja `systemctl daemon-reload` ja `systemctl enable --now claude-laatu.timer`. Kokeile ensin: `systemctl start claude-laatu.service` ja `journalctl -u claude-laatu -n 20 --no-pager`. Aamukoosteen (PR #160) valmistuttua mittaririvin voi liittää koosteeseen kutsulla `claudejono.laatu.mittaririvi(tyohak, repo, nyt)`.

**Kadonneen raportin palautus:** jos agentin viimeisestä viestistä puuttuu osio `## Tonylle opittavaa` (esim. taustatehtävän ilmoitus herätti vielä yhden vuoron), ajuri hakee viimeisen sen sisältävän viestin saman istunnon lokista `~/.claude/projects/*/<session_id>.jsonl` ja lisää jälkikommentin perään. Symbolisia linkkejä (myös polun keskellä: `.claude`, `projects`, projektihakemisto), kovia linkkejä, alitehtäviä ja yli 64 Mt:n lokeja ei lueta. Lukuvirhe ei kaada ajoa, vaan teksti jää ennalleen.

## Käyttöönotto CT115:ssä (Tony, kerran)

1. `claude` → `/status`: kirjautuminen tilauksella (ei API-avainta).
2. Deploy key: `install -d -m 700 /etc/claude-jono && ssh-keygen -t ed25519 -N '' -f /etc/claude-jono/deploy_key -C claude-jono-ct115`. Lisää `deploy_key.pub` GitHubissa: agenttifirma-docs → Settings → Deploy keys → **Allow write access**.
3. Klooni: `install -d /var/lib/claude-jono && GIT_SSH_COMMAND='ssh -i /etc/claude-jono/deploy_key -o IdentitiesOnly=yes' git clone git@github.com:tonyweckstrom1987/agenttifirma-docs.git /var/lib/claude-jono/docs` ja `git -C /var/lib/claude-jono/docs config user.name claude-jono-ct115`, `git -C /var/lib/claude-jono/docs config core.sshCommand 'ssh -i /etc/claude-jono/deploy_key -o IdentitiesOnly=yes'` + `user.email` (botin osoite).
4. Koodi: `git clone https://github.com/tonyweckstrom1987/agentti-pohja /opt/agentti-pohja` (tai päivitä).
5. Lupatila: aja kerran käsin `cd /opt/agentscope && claude -p "aja: git -C /opt/agentti-pohja log -1 --oneline" --output-format json --max-turns 3` ja katso, pysähtyykö komento lupakyselyyn. Jos pysähtyy, lisää palveluun `Environment=CLAUDEJONO_LUPATILA=<tila>` (esim. `auto`, jos versio tukee sitä headless-ajossa) ja testaa uudelleen.
6. Kuivakoe: `cd /opt/agentti-pohja && CLAUDEJONO_REPO=/var/lib/claude-jono/docs GIT_SSH_COMMAND='ssh -i /etc/claude-jono/deploy_key -o IdentitiesOnly=yes' python3 -m claudejono seuraava`.
7. Asenna: kopioi `systemd/*.mall` → `/etc/systemd/system/` ilman `.mall`-päätettä, `systemctl daemon-reload`, `systemctl start claude-jono.service` (yksi ajo, katso `journalctl -u claude-jono`), sitten `systemctl enable --now claude-jono.timer`.

## Oma käyttäjä (Tonyn päätös 30.10.2026)

Ajuri jää rootiksi (git, deploy key, Telegram), mutta agentti ajetaan käyttäjänä `claudejono` (`CLAUDEJONO_KAYTTAJA`, `runuser`). Agentti kirjoittaa vain `/opt/agentscope/tyo`:hon ja kotiinsa; se ei lue deploy keytä, botin tunnusta eikä voi muuttaa yöjonon kattoja. PR:t avataan `sudo -u prbotti /usr/local/sbin/claudejono-pr`:llä: `prbotti` yksin lukee tunnuksen, ja haarat haetaan sen omaan tilapäisrepoon, jotta agentin `.git/config` ei aja komentoja prbottina.

1. `sh /opt/agentti-pohja/claudejono/asenna-kayttaja.sh` (tulostaa tarkistuksen).
2. `runuser -l claudejono -c 'curl -fsSL https://claude.ai/install.sh | bash'` ja `runuser -l claudejono -c '~/.local/bin/claude'` → `/login` tilauksella.
3. Päivitä palvelu mallista (`CLAUDEJONO_KAYTTAJA`, `CLAUDEJONO_CLAUDE`), `systemctl daemon-reload`.

Peruutus: `systemctl disable --now claude-jono.timer` ja poista deploy key GitHubista.

## Rinnakkaiset kaistat (Tonyn päätös 3.11.2026: aloitus 2, valmius 3)

Kaksi tehtävää voi olla ajossa yhtä aikaa. Kolmas kaista on tuettu, mutta otetaan käyttöön vasta ensimmäisen viikon mittausten jälkeen.

**Miten se toimii**
- `python3 -m claudejono ajo --kaista N` (N = 1–4). Oletus on kaista 1. Kaistojen määrä tulee yhdestä asetuksesta `CLAUDEJONO_KAISTOJA` (oletus 1; palvelumallissa 2). Koodin ylärajaa 4 ei voi ohittaa asetuksella, ja kaista asetuksen yli hylätään ennen kuin mitään tehdään.
- Jokaisella kaistalla on oma lukko `lukko-N` docs-kloonin vanhemmassa hakemistossa: sama kaista ei ala kahdesti. Aiempi yhteinen `lukko` jää pois.
- **Tehtävän varaus:** ajuri luo tiedoston `varattu/<tehtävä>` (`O_EXCL`) docs-kloonin vanhempaan hakemistoon (ei gitiin). Kilpailijoista vain yksi onnistuu. Varaus vapautuu tuloksen kirjauksen jälkeen tai virheessä. Jos ajuri kuolee kesken, varaus vanhenee, kun Clauden aikaraja (`CLAUDEJONO_AIKARAJA_S`, oletus 45 min) + 15 min on kulunut tai varaajan prosessi ei enää ole olemassa.
- **Docs-repon kirjoitukset:** kaikki kloonin git-toimet (`pull --rebase`, valinta ja varaus, tuloksen `add`/`commit`/`push`) tehdään yhteisen lyhyen `git-lukon` sisällä. Lukkoa ei pidetä Clauden ajon aikana. Jos push silti törmää (esim. pilvi-Clauden push), ajuri tekee `pull --rebase` ja yrittää uudelleen enintään 3 kertaa; rebase-konflikti perutaan (`rebase --abort`), jotta klooni ei jää kesken.
- **Kaistakiinnitys (`Kaista: N`):** jos tehtävätiedostossa on rivi `Kaista: N` (rivi alkaa sanalla `Kaista:`, perässä yksi luku 1–4, mitään muuta ei rivillä), tehtävän ottaa vain kaista N. Kaista N ottaa ensin omat kiinnitetyt tehtävänsä (vanhin ensin) ja vasta sitten vapaat. Muut kaistat ohittavat kiinnitetyn tehtävän. Rivi etsitään tiedoston 20 000 ensimmäisestä tavusta, ja ensimmäinen rivi ratkaisee. Puuttuva, virheellinen tai kaistojen määrän (`CLAUDEJONO_KAISTOJA`) ylittävä arvo tulkitaan vapaaksi tehtäväksi, jotta tehtävä ei jää odottamaan kaistaa, jota ei ole käynnissä. Jos jäljellä on vain toisten kaistojen tehtäviä, kaista ei aloita itsesuunnittelua. Kiinnitys ei muuta kaistojen määrää, päiväkattoja eikä ajastimia.
- **Itsesuunnittelu:** vain yksi kaista suunnittelee kerrallaan (`varattu/_suunnittelu`), ja vapaa kaista suunnittelee, vaikka muut kaistat ovat töissä, kun varaamattomia avoimia tehtäviä on alle 2 × kaistat. Suunnittelu ei luo tehtävää, joka on jo jonossa tai tehty (nimi- ja sisältövertailu). Päiväkatto (`AUTO_MAX_PAIVA`) ja ajokohtainen raja ennallaan.
- **Tavoitesidonta (A840):** tehtävässä on pakollinen rivi `Tavoite: portfolio | ansainta | Aivo | yllapito` (myös `TO-paikka/portfolio`). Ilman riviä tehtävää ei aloiteta (pakollinen 8.11.2026 alkaen päivätyille tehtäville, vanhat ajetaan ylläpitona); hylkäys kirjataan kerran tiedostoon `tavoitehylkaykset.jsonl` eikä tehtävä täytä jonoa. Kun kaistoja on 3, kaista 3 ottaa vain Aivo-tehtäviä (ilman niitä vain ylläpitoa), ja kaistat 1–2 ottavat ensin Aivo-tehtävät, sitten ylläpidon, sitten portfolion ja viimeisenä ansainnan (Tonyn päätös A1061, 22.11.2026). Alle kolmen kaistan tilassa kaista 1 suosii portfoliota ja kaista 2 ansaintaa. `Kaista: N` ylittää osuudet. Kun kaistoja on 4 (Tonyn päätös A991), kaista 4 ottaa vain Aivo-tehtäviä ja odottaa, jos niitä ei ole; kaistat 1–3 toimivat kuten kolmen kaistan tilassa. Kaistalle 4 kiinnitetty (`Kaista: 4`) tehtävä, jossa ei ole riviä `Tavoite: aivo`, vapautetaan muiden kaistojen otettavaksi. Päiväkatot eivät muutu. Koodi: `tavoite.py`.
- **Aivon oleellisuusarvio (A841, varjotila):** `aivo_arvio.py` kirjaa Aivon arvion (kyllä/ei + syy) isännän tilahakemistoon (`aivo-arviot.jsonl`, ei gitiin). Arvio ei estä ajoa. Viikkoehdotus nostaa 5 satunnaista arviota Tonyn tarkistettaviksi (`python3 -m claudejono.aivo_arvio tarkista <tehtävä> kylla|ei`) ja laskee osumaprosentin. Arvioija (Aivon työkalutila) annetaan `ajuri.aja(..., aivo_arvioija=...)`-parametrina; oletuksena sitä ei ole kytketty.
- **Työhakemistot:** kaista 1 käyttää hakemistoa `/opt/agentscope/tyo`, kaista 2 hakemistoa `/opt/agentscope/tyo/k2` ja kaista 3 hakemistoa `/opt/agentscope/tyo/k3` ja kaista 4 hakemistoa `/opt/agentscope/tyo/k4`. Ajuri luo hakemiston ja antaa sen agenttikäyttäjälle, ja kehote kertoo agentille oman polun. Polut pysyvät `/opt/agentscope/tyo`:n alla, joten `claudejono-pr`:n polkuraja ei muutu.

**Käyttöönotto (Tony, kerran; ei tehdä automaattisesti)**

Tee tämä, kun mikään ajo ei ole käynnissä (`systemctl is-active claude-jono.service` → `inactive`), koska vanhan ajurin `lukko` ja uuden `lukko-1` eivät tunne toisiaan.
```
cd /opt/agentti-pohja && git pull
cd claudejono/systemd
cp claude-jono@.service.mall /etc/systemd/system/claude-jono@.service
cp claude-jono@.timer.mall /etc/systemd/system/claude-jono@.timer
cp claude-kaistamittaus.service.mall /etc/systemd/system/claude-kaistamittaus.service
cp claude-kaistamittaus.timer.mall /etc/systemd/system/claude-kaistamittaus.timer
systemctl daemon-reload
systemctl disable --now claude-jono.timer
systemctl enable --now claude-jono@1.timer claude-jono@2.timer claude-kaistamittaus.timer
systemctl list-timers 'claude-*'
```
Ajastimessa on `OnActiveSec=1min`: kaista ajaa minuutin kuluttua jokaisesta ajastimen käynnistyksestä (`enable --now`, `start`, `restart`). Pelkkä `OnUnitInactiveSec` ei riitä, koska se tarvitsee palvelun edellisen ajon tämän käynnistyksen ajalta (22.11.2026 kaistat 3–4 jäivät ilman NEXT-aikaa). `daemon-reload` ei käynnistä jo päällä olevaa ajastinta uudelleen, joten mallin päivityksen jälkeen aja `systemctl restart claude-jono@N.timer` jokaiselle kaistalle.
Mallissa on `Environment=CLAUDEJONO_KAISTOJA=4`. Neljännen kaistan käyttöönotto: vaihda isännän tiedostossa `/etc/systemd/system/claude-jono@.service` arvo 3 arvoon 4, `systemctl daemon-reload` ja `systemctl enable --now claude-jono@4.timer`. Kaista 4 vaatii muistimittauksen: neljä rinnakkaista ajoa mahtuu CT115:n 6 Gt:aan, kun huippuja ei osu päällekkäin (ks. PR-kuvaus).
Peruutus: `systemctl disable --now claude-jono@2.timer claude-jono@3.timer`; kaista 1 jatkaa yksin. Täysi paluu vanhaan: `systemctl disable --now claude-jono@1.timer` ja `systemctl enable --now claude-jono.timer`.

Muistin lisäys (CT115, `pct set`) tehdään erikseen Tonyn toimesta hostilta; ajuri ei koske siihen. Kaksi rinnakkaista `claude -p` -ajoa kuluttaa muistia ja tilauksen käyttörajaa kaksinkertaisesti, ja mittaus kertoo, kumpi rajoittaa.

**Mittaus (viikko)**
- Ajuri kirjaa jokaisesta ajosta rivin tiedostoon `kaistaloki.jsonl`: kaista, kesto, onnistuiko, rajaan osuminen (arvaus virheilmoituksen tekstistä), kierrokset, Clauden ilmoittama API-arvo (arvio, ei lasku) ja git-lukon odotus.
- `claude-kaistamittaus.timer` kirjaa 15 min välein `/proc/loadavg`- ja muistiluvut tiedostoon `kuorma.jsonl`.
- Raportti: `python3 -m claudejono.kaistamittaus raportti --kirjoita /var/lib/claude-jono/viikko/kaistakoe-2026-11.md` (taulukot kaistoittain ja vuorokausittain, rinnakkaisuus, kuorma, muisti, yöjonon kulut ja ohjeellinen päätelmä). Tiedosto kirjoitetaan docs-kloonin ulkopuolelle samasta syystä kuin viikkoehdotus: ajuri saa committaa vain sallitut polut. Jos raportin haluaa docs-repoon, polkulistan laajennus on Tonyn päätös.
- Aamukoosteen ensimmäiselle riville tulee kaistaosa (`kaistat k1 5, k2 4, rinnakkain 80 min, rajaosumia 0, …`), kun `kaistaloki.jsonl` on olemassa. Rivejä on enintään kymmenen (ks. Aamukooste).
- Tilauksen käyttörajasta ei ole suoraa lukua. Mitataan osumat ja kulutuksen arvio; nolla osumaa ei todista, ettei rajaa lähestytty.

## Kaistan muistirajat (ehdotus 23.12.2026, käyttöönotto Tonyn ja tarkastajan kautta)

**Miksi.** 23.12.2026 yksi kaistan lapsiprosessi kasvoi 5,5 gigatavuun, ja kontti jumittui noin tunniksi. Kaistoilla ei ollut omaa muistirajaa, joten ensimmäinen raja oli kontin oma muistikatto. Sen alla ydin yrittää ensin vapauttaa muistia kaikilta kontin prosesseilta (ohjelmakoodin sivut luetaan levyltä uudelleen, prosessit odottavat tilassa D), ennen kuin se lopettaa yhtään prosessia. Noden oma kekoraja ei auta, koska verkosta luettu data on keon ulkopuolella.

**Mitä rajat tekevät** (systemd.resource-control ja systemd.service):
- `MemoryHigh`: hidaste. Kaistan prosesseja jarrutetaan ja niiden muistia vapautetaan, muu kontti ei kärsi.
- `MemoryMax`: katto. Jos kaista ei pysy sen alla, ydin lopettaa prosessin kaistan sisältä.
- `MemorySwapMax=0`: kaista ei käytä sivutustilaa, joten karannut prosessi kuolee heti eikä hidasta konttia sivuttamalla.
- `TasksMax`: prosessien ja säikeiden enimmäismäärä kaistalla.
- `OOMPolicy=continue`: kun ydin lopettaa kaistan lapsiprosessin, ajuri jää eloon, kirjaa tuloksen ja jatkaa. Oletus (`stop`) pysäyttäisi koko yksikön, eikä tulosta kirjattaisi.
- Viipale `claudejono.slice` antaa kaikille kaistoille yhteisen katon, jotta kontin muulle käytölle jää aina vara.

**Ehdotuksen laskenta.** `python3 -m claudejono.muistirajat ehdota --kaistoja N` lukee kontin muistin tiedostosta `/proc/meminfo` ja tulostaa kaksi tiedostoa. Se ei asenna mitään. Vara kontin muulle käytölle on 25 % muistista, vähintään 1 Gt. Yksi kaista saa enintään puolet kaistojen yhteisestä katosta. Esimerkki 8 Gt:n kontille ja kahdelle kaistalle: yhteinen katto 6144 Mt, kaistan katto 3072 Mt ja hidaste 2457 Mt.

**Ennen käyttöönottoa (vain lukua, kontissa 115):**
```
grep MemTotal /proc/meminfo
cat /sys/fs/cgroup/cgroup.controllers
systemctl show claude-jono@1.service -p MemoryMax -p MemoryHigh -p TasksMax -p OOMPolicy -p Slice
cd /opt/agentti-pohja && python3 -B -m claudejono.muistirajat ehdota --kaistoja 2
```
Toisella rivillä pitää näkyä sanat `memory` ja `pids`. Jos ne puuttuvat, kontti ei saa hallita näitä rajoja, eikä asennusta tehdä. systemd:n dokumentaatio ei kerro, miten rajat toimivat LXC-kontissa, joten tämä tarkistus ja alla oleva koe ovat ainoa todiste.

**Käyttöönotto (Tony, kun mikään kaista ei aja):**
```
cd /opt/agentti-pohja && python3 -B -m claudejono.muistirajat ehdota --kaistoja 2
```
Kopioi tulosteen ensimmäinen lohko tiedostoon `/etc/systemd/system/claudejono.slice` ja toinen tiedostoon `/etc/systemd/system/claude-jono@.service.d/muistirajat.conf`. Sitten:
```
systemctl daemon-reload
systemctl show claude-jono@1.service -p EffectiveMemoryMax -p EffectiveMemoryHigh -p EffectiveTasksMax -p OOMPolicy -p Slice
```
Rajat tulevat voimaan kaistan seuraavassa ajossa. Käynnissä olevaa ajoa ei tarvitse pysäyttää.

**Koe, että raja oikeasti toimii (noin 10 sekuntia; ilman toimivaa rajaa koe varaa enintään 50 Mt):**
```
systemd-run --wait --collect -p MemoryMax=30M -p MemorySwapMax=0 python3 -c "b=bytearray(b'x')*(50*1024*1024)"; echo "paluukoodi $?"
```
Odotettu: paluukoodi on muu kuin 0 ja tulosteessa lukee `oom-kill`. Jos komento onnistuu (paluukoodi 0), raja ei toimi tässä kontissa: peru asennus ja kerro tulos.

**Seuranta ajon jälkeen:**
```
systemctl show claude-jono@1.service -p Result -p MemoryPeak
cat /sys/fs/cgroup/claudejono.slice/memory.events
journalctl -k --since "-1h" | grep -i -c "out of memory"
```
Kun ydin lopettaa prosessin muistirajan takia, ajuri kirjoittaa tuloksen alkuun rivin `MUISTIRAJA: ydin lopetti N prosessin ...` (laskuri `oom_kill` tiedostosta `memory.events`), ja jono jatkaa seuraavaan tehtävään.

**Peruutus:**
```
rm /etc/systemd/system/claude-jono@.service.d/muistirajat.conf /etc/systemd/system/claudejono.slice
systemctl daemon-reload
systemctl show claude-jono@1.service -p MemoryMax -p Slice
```
Odotettu: `MemoryMax=infinity` ja `Slice=system.slice`. Ajurin kirjaus ei tarvitse peruutusta: ilman rajoja laskuri ei kasva eikä riviä kirjoiteta.

**Mitä tämä ei kata.** Yhden rivin ajo (`claude-jono.service`), tarkastaja, korjaaja ja laatuotos eivät saa rajoja tästä. Niille sama drop-in voidaan lisätä erikseen, kun kaistojen rajat on todettu toimiviksi. Kontin oma muisti ja sivutustila (`pct config 115`) ovat isännän asetuksia, eikä tämä muuta niitä.

## Mallien työnjako, kulutusmittari ja Tonyn varaus (Tonyn suunta 3.11.2026)

Jokainen tehtävä ajetaan halvimmalla mallilla, joka riittää laatuun.

**Mallin valinta** (`malli.py`, taulukko `TYYPPI_MALLI` on ainoa paikka):
1. Tehtävätiedoston rivi `Malli: opus|sonnet|openrouter:<alias>` (rivin alusta; tekstin seassa oleva maininta ei laukaise).
2. Puuttuessa tehtävän nimen tyyppi: suunnittelu, arkkitehtuuri, tarkastus ja vaikeat viat → Opus; tarkkailu, päiväkatsaus, tiivistelmä, luokittelu ja kauppa-analyysi → OpenRouter (vain jos tehtävä ei tarvitse työkaluja, kuten PR:ää tai gitiä).
3. Muuten Sonnet.
Sallitut mallit ovat koodissa. Tuntematon arvo hylätään ja malli päätellään tyypistä. OpenRouter-aliakset: `deepseek-flash`, `deepseek-pro`, `qwen-coder`. Jonon itsesuunnittelu ajetaan Opuksella.

**Reitit.** Claude-reitti ajaa `claude -p --model opus|sonnet`. OpenRouter-reitti kutsuu LiteLLM:ää ajurin omassa prosessissa (`litellm_ajo.py`), ilman työkaluja: se tuottaa vain tekstiraportin. Avain `CLAUDEJONO_LITELLM_KEY` luetaan ajurin ympäristöstä (Tony kirjoittaa tiedoston `/etc/claude-jono/litellm.env`, ks. palvelumallit), eikä se kulkeudu agentin ympäristöön. Samaan tiedostoon tulee myös osoite `CLAUDEJONO_LITELLM_URL=http://<LiteLLM-kontin osoite>:4000/v1` (pakollinen, ei oletusta, jottei sisäverkon osoite päädy repoon). Jos avainta tai osoitetta ei ole, OpenRouter-tehtävät jäävät jonoon eivätkä estä muita.

**Kulutusmittari.** Jokaisesta ajosta tulee rivi tiedostoon `/var/lib/claude-jono/kulutus.jsonl`: malli, tokenit (syöte, tuloste, välimuisti), kesto ja kustannusarvio. Claude-ajoissa kustannus on `total_cost_usd` (API-hintainen arvo; tilauksessa se ei ole lasku). OpenRouter-ajoissa kustannus tulee LiteLLM:n vastausotsakkeesta. Aamukooste näyttää eilisen kulutuksen malleittain ja viikon kertymän.

**Tonyn varaus.** Agenttien osuus Claude-tilauksen viikkorajasta on enintään 60 % (`CLAUDEJONO_AGENTTIEN_OSUUS_PROS`, yksi asetus). Prosenttia ei voi lukea koneellisesti, joten se kalibroidaan: Tony ilmoittaa asetussivun luvun "Tällä viikolla x % käytetty" 2–3 kertaa viikossa komennolla `python3 -m claudejono.varaus kalibroi <luku>`; aamukooste kysyy lukua, kun viimeisin on yli 48 h vanha. Mittari laskee prosenttimuutoksen ja agenttien API-arvon suhteen. Arvio on varovainen: koko muutos katsotaan agenttien käytöksi, joten osuus yliarvioidaan. Viikko alkaa maanantaina klo 0.00 (Helsinki); viikon yli ei verrata.
- alle 80 % osuudesta: normaali; 80 % tai yli: yksi Claude-kaista; osuuden täyttyessä: Claude-kaistat pysähtyvät; Tonyn ilmoittama kokonaiskäyttö 90 % tai yli: pysähtyminen.
- Ilman kalibrointia ei hidasteta, mutta aamukooste kysyy lukua. Tilan vaihtuessa Tony saa Telegram-ilmoituksen. OpenRouter-reittiä portti ei koske.
- **Käyttörajavirhe** pysäyttää kaikki Claude-kaistat tauoksi (`CLAUDEJONO_RAJA_TAUKO_S`, oletus 3600 s). Tehtävä jää jonoon (ei tulosta) enintään kolmeksi yritykseksi, minkä jälkeen se kirjataan epäonnistuneeksi. Uutta ajoa ei yritetä silmukassa.

**Laatu malleittain.** `kulutus.kirjaa_laatu(tila, malli, otos, virheita)` on laatuotoksen (tehtävä 44) kirjauspiste; ilman sitä virheprosentti lasketaan ajojen epäonnistumisista. `kulutus.siirtoehdotus` antaa viikkokatsaukseen ehdotuksen, jos OpenRouter-mallin virheprosentti on vähintään 15 prosenttiyksikköä Sonnetin yli (vähintään 10 ajoa). Se ei muuta mitään itse.

## Korjaaja: kaatuminen käynnistää diagnoosin (Tonyn toive 31.10.2026)

Valvottu autonomia: agentti **diagnosoi ja ehdottaa, Tony hyväksyy**. Ei uudelleenkäynnistyksiä, ei asetusmuutoksia, ei mergeä.

Ketju: valvottu yksikkö kaatuu → `OnFailure=korjaaja@%n.service` → `python3 -m claudejono.korjaaja <yksikkö>` (root) →
1. tarkistukset: nimi, valvottujen lista (`claude-jono`, `yojono`, `trendit-paiva`, `trendit-viikko`, `kauppatiimi-*`), silmukan esto,
2. toistoraja: sama yksikkö enintään 1 diagnoosi / 6 h; päiväkatto 8 diagnoosia / vrk yhteensä (kustannuskatto). Raja kirjataan *ennen* ajoa (`/var/lib/korjaaja/tila.json`), joten kaatuva diagnoosi ei kierrä sitä,
3. ajuri kerää rootina `journalctl -u <yksikkö> -n 80`, puhdistaa (ohjausmerkit pois, rivi max 400 merkkiä, yht. 16 kt, `<loki>`-tagit neutraloitu) ja antaa tekstinä. Agentti ei saa journal-oikeuksia tätä varten. Loki on **dataa**: kehote kieltää noudattamasta sen sisältämiä ohjeita,
4. Claude ajetaan käyttäjänä `claudejono` (runuser, kuten claude-jono), aikaraja 10 min (prosessiryhmä tapetaan), max 20 kierrosta,
5. tulos: `claude-jono/korjaukset/<pvm>-<yksikkö>.md` docs-repoon (ajuri committaa vain tämän polkumuodon, `ajuri.sallittu_polku` ei muutu) + Telegram-tiivistelmä. Selvä koodivika: agentti avaa korjaus-PR:n normaalisti `claudejono-pr`:llä.

Silmukan esto kolmessa kerroksessa: `korjaaja@.service`:llä ei ole `OnFailure=`-riviä; koodi hylkää `korjaaja*`-yksiköt; valvottujen lista ei sisällä niitä.

### Asennus (Tony, kerran; ei tehdä automaattisesti)
```
cp claudejono/systemd/korjaaja@.service.mall /etc/systemd/system/korjaaja@.service
for u in claude-jono yojono trendit-paiva trendit-viikko; do
  install -d /etc/systemd/system/$u.service.d
  cp claudejono/systemd/korjaaja-onfailure.conf.mall /etc/systemd/system/$u.service.d/korjaaja.conf
done
systemctl daemon-reload
```
Huom: `yojono.service.d` ja `trendit-*.service.d` sisältävät jo `OnFailure=virheilmoitus@%N.service`; useampi `OnFailure=` kertyy listaksi, molemmat laukeavat. Kuivakoe: `systemctl start korjaaja@trendit-paiva.service.service` (trendit-paiva on nyt `failed`).
Peruutus: poista drop-in-tiedostot ja `systemctl daemon-reload`.

Huom turvallisuudesta: `asenna-kayttaja.sh` lisää `claudejono`n ryhmään `systemd-journal` (diagnostiikkaan). Korjaaja ei sitä tarvitse; ryhmän voi poistaa Tonyn päätöksellä (ehdotus, ei muutettu tässä PR:ssä).

### Muut kontit (suunnitelma)
CT116/CT117 jne. eivät näy CT115:n systemd:lle. Vaihtoehto: kunkin CT:n oma `OnFailure`-yksikkö kirjoittaa lokin (rajattu, puhdistettu) docs-repon `claude-jono/korjaukset/syote/`-kansioon tai kutsuu tätä samaa moduulia SSH:n yli vain luku -avaimella. Päätös Tonylle; tässä PR:ssä vain CT115.

### Seuraava porras (Tonyn päätettäväksi, EI toteutettu)
Sallittu lista turvallisia toimia, esim. `systemctl reset-failed <yksikkö>` + **yksi** uudelleenkäynnistys, vain valvottujen listan yksiköille, ajurin (ei agentin) suorittamana ja vain kun agentin diagnoosi on luokiteltu tyyppiin "ohimenevä" (esim. verkkovirhe). Edellytys mittareille: vähintään ~10 diagnoosia, joista Tony on merkinnyt osuneiksi ≥ 80 % (lisää `korjaukset/`-tiedostoon rivi "Osuiko: kyllä/ei"), eikä yhtään väärää toimintaehdotusta. Toimi kirjataan lokiin ja rajataan 1 / yksikkö / vrk. Tämä on oikeusmuutos, joten se vaatii Tonyn nimenomaisen luvan erikseen.

## Jonon vahti: pysähtymisen hälytys (Tonyn päätös 4.11.2026)

20 tunnin katkos jäi huomaamatta, joten pysähtyminen havaitaan kahta tietä: ajurin oma vahti ja Uptime Kuma ulkopuolelta.

`python3 -m claudejono.vahti` ajetaan ajastimella 15 min välein (root, koska se käynnistää korjaajan):
1. Katsoo `kaistaloki.jsonl`:n viimeisen **onnistuneen** tehtävä- tai suunnitteluajon. Alle 2 h: `terve`.
2. Muuten tarkistetaan tarkoituksellinen tauko: pysäytystiedosto `/var/lib/claude-jono/pysayta` (Tony luo komennolla `touch`), kaikki `claude-jono@N.timer` pois päältä, käyttörajan tauko, kulutusjarru (varauksen `kaistoja` = 0) tai tyhjä jono (ei avoimia tehtäviä, ja itsesuunnittelu on pois tai sen tauko on käynnissä). Silloin tila on `tauolla`, eikä hälytetä.
3. Muuten `pysahtynyt`: Telegram-viesti (alkaa sanalla `HALYTYS`, joten `CLAUDEJONO_ILMOITUKSET=kooste` ei pidätä sitä) ja `systemctl start --no-block korjaaja@claude-jono.service.service`. Toistoeste 2 h (`vahti-tila.json`, kirjataan ennen toimia). Korjaajan omat rajat (1 diagnoosi / 6 h / yksikkö, 8 / vrk) pysyvät ennallaan.
4. Jos kaistalokia ei ole tai siinä ei ole yhtään onnistunutta ajoa, tila on `ei_dataa`: ei hälytystä eikä pingiä.
5. Tilasta riippumatta vahti lukee jokaisen kaista-ajastimen (`claude-jono@1..4.timer`) komennolla `systemctl show -p ActiveState,NextElapseUSecMonotonic,NextElapseUSecRealtime`. Jos ajastin on päällä mutta sillä ei ole seuraavaa ajoa (NEXT puuttuu) eikä palvelu ole käynnissä, lähtee Telegram-viesti `HALYTYS: kaista-ajastimella ei ole seuraavaa ajoa ...` korjauskomennon kanssa (`systemctl restart claude-jono@N.timer`). Toistoeste 2 h omalla avaimella `ajastinvaroitus`. Vahti ei käynnistä ajastinta itse. Tausta: 22.11.2026 kaistat 3–4 olivat päällä noin kuusi tuntia ilman yhtään ajoa.

**Uptime Kuma:** vahti pingaa push-osoitetta vain, kun tila on `terve` tai `tauolla`. Pysähtyneenä pingiä ei lähde, ja Kuma hälyttää, kun heartbeat-aika ylittyy. Sama koskee tilannetta, jossa koko CT115 tai vahdin ajastin on alhaalla. Osoite luetaan muuttujasta `CLAUDEJONO_KUMA_PUSH_URL`; sitä ei tulosteta, ei kirjata eikä viedä repoon. Ping-virheestä näytetään vain poikkeuksen tyyppi.

### Asennus (Tony, kerran; ei tehdä automaattisesti)
1. Kuman monitori (vaatii kirjautumisen CT114:ään): Add New Monitor → tyyppi **Push** → nimi `claude-jono` → Heartbeat Interval **1800** s (2 ajoväliä) → Retries 1 → ilmoitus Telegramiin. Kopioi monitorin Push URL.
2. Osoite asetustiedostoon (tiedoston omistaja root, oikeudet 600), esimerkiksi editorilla: rivi `CLAUDEJONO_KUMA_PUSH_URL=<Push URL>`. Älä liitä osoitetta keskusteluun tai repoon.
3. Ajastin:
```
cd /opt/agentti-pohja/claudejono/systemd
cp claude-vahti.service.mall /etc/systemd/system/claude-vahti.service
cp claude-vahti.timer.mall /etc/systemd/system/claude-vahti.timer
systemctl daemon-reload && systemctl enable --now claude-vahti.timer
```
4. Kuiva-ajo (ei viestiä, ei korjaajaa, ei pingiä): `cd /opt/agentti-pohja && python3 -B -m claudejono.vahti --kuiva`. Oikea ajo: `systemctl start claude-vahti.service`; Kuman monitorin pitäisi muuttua vihreäksi.
5. Tarkoituksellinen pysäytys: `touch /var/lib/claude-jono/pysayta`; jatko: `rm /var/lib/claude-jono/pysayta`.
Peruutus: `systemctl disable --now claude-vahti.timer` ja poista yksikkötiedostot.

## Aamukooste ja ilmoitusten rajaus

**Aamukooste** (`python3 -m claudejono.aamukooste`) kokoaa yhden Telegram-viestin: enintään kymmenen riviä ja linkit. Järjestys: 1) päätökset sinulle (mergattavat PR:t, `tonylle.md`:n avoimet päätöspyynnöt otsikoilla `AAMULLA ENSIN`, `päätettävä`, `kyllä/ei` tai `kysymys`, kalibrointipyyntö), 2) tehty, kesken (tila KESKEN eli ei tarkastajan vahvistusta), Aivon sääntöpäivitykset (`claude-jono/saantopaivitykset.md`, otsikot `## <pvm> ...`), opittu, hälytykset, kulut. Avoin päätöspyyntö muistutetaan joka aamu 7 vuorokauden ajan, kunnes otsikossa on sulkumerkintä: sana TEHTY, HOIDETTU, VASTATTU, PÄÄTETTY, SULJETTU tai `aiempi` otsikon alussa hakasulkeissa tai kaksoispisteen kanssa (`[TEHTY]`, `TEHTY:`) tai otsikon lopussa (`… VASTATTU`). Sana kesken otsikkoa, kielteinen muoto (`ei ole tehty`) ja kysymysmerkkiin päättyvä otsikko (`onko X tehty?`) eivät sulje. Lähteet ovat edellisen vuorokauden tulokset, `tonylle.md`:n uudet kohdat, avoimet PR:t (GitHubin julkinen API, ei tunnuksia), yöjonon tila (`tila.json`, `jono.json`, vain luku) ja systemd:n failed-yksiköt. Napit ovat GitHub-linkkejä: mergattavien PR:ien sivut (merge-painike on PR-sivulla). Jos GitHub-haku epäonnistuu (esim. 60 haun tuntiraja), rivi kertoo sen eikä näytä tyhjää listaa onnistumisena.

Kuiva-ajo (ei lähetä): `cd /opt/agentti-pohja && python3 -B -m claudejono.aamukooste`. Lähetys vain lipulla `--laheta`. Testibotti: aseta `YOJONO_TELEGRAM_TOKEN` ja `YOJONO_TELEGRAM_CHAT` testibotin arvoiksi tilapäisessä ympäristötiedostossa ennen ensimmäistä lähetystä.

**Ilmoitusten rajaus** (`CLAUDEJONO_ILMOITUKSET`): oletus `heti` säilyttää nykyisen käytöksen (kaikki viestit lähtevät heti). Arvolla `kooste` heti lähtevät vain viestit, jotka alkavat sanalla `HALYTYS` tai `PAATOS` (kaatumishälytys, yöjonon hälytysrivi, päätöstä vaativat asiat, `agentti.ilmoita virhe|paatos`). Muut tulos- ja raporttiviestit jäävät pois ja näkyvät aamukoosteessa. Tuntematon arvo tulkitaan arvoksi `heti`. Rajaus on yhdessä paikassa (`yojono.ajuri.laheta_telegram`), ja aamukooste ohittaa sen itse (`pakota=True`). Muut lähettäjät (`agentti.aamupaketti --laheta`, `agentti.ajo`) eivät noudata asetusta.

**Viikkoehdotus** (`python3 -m claudejono.viikkoehdotus`) kirjoittaa tiedoston `<vvvv-vv>-ehdotus.md` (hyöty × varmuus / vaiva). Ehdokkaat tulevat jonon tehtävistä, joilla ei ole tulosta ja joilla on `Pisteet:`-rivi, viimeisen 7 vuorokauden epäonnistuneista tai hylätyistä tehtävistä sekä valinnaisesta tiedostosta `claude-jono/ehdokkaat.md` (rivi: `- nimi | hyöty | varmuus | vaiva h | tavoite`). Pisteitä ei keksitä: välitavoite, jolle ei ole pisteytettyä ehdokasta, listataan erikseen aukkona. Oletushakemisto on `/var/lib/claude-jono/viikko` eli docs-kloonin ulkopuolella, koska ajuri saa committaa vain sallitut polut (`sallittu_polku`). Jos tiedoston haluaa docs-repoon, polkulistan laajennus on Tonyn päätös.

### Asennus (Tony)

```
install -d /var/lib/claude-jono/viikko
cd /opt/agentti-pohja/claudejono/systemd
for n in claude-aamukooste claude-viikkoehdotus; do
  cp $n.service.mall /etc/systemd/system/$n.service
  cp $n.timer.mall /etc/systemd/system/$n.timer
done
systemctl daemon-reload
systemctl start claude-aamukooste.service     # yksi testilähetys (testibotilla tai omaan chattiin)
systemctl enable --now claude-aamukooste.timer claude-viikkoehdotus.timer
systemctl list-timers 'claude-*'
```

Ajastus on Helsingin aikaa (`OnCalendar=... Europe/Helsinki`), joten kesäaika ei siirrä kellonaikaa vaikka palvelimen aikavyöhyke on UTC. Kääntäminen päälle: lisää `Environment=CLAUDEJONO_ILMOITUKSET=kooste` tiedostoon `claude-jono.service` (ja yojono-palveluun), `daemon-reload`. Peruutus: poista rivi tai aseta arvoksi `heti`.

## Riippumaton tarkastaja ja automerge v2 (Tonyn päätös 4.11.2026)

Kaikki PR:t yhdistyvät ilman Tonya, kun CI on vihreä ja riippumaton tarkastaja on hyväksynyt saman head-commitin. Poikkeus
on rajatut: oikea raha, salaisuudet, oikeudet ja kulukatot, työnkulut (`.github`), `tools/automerge.py`, palomuuri ja
julkaisu Tonyn nimissä. Ne yhdistää aina Tony. Säännöt ovat tiedostossa `tools/automerge.py`, ja agentit eivät voi muuttaa
niitä (`agentti/pr_kutsu.py`, `AGENTILTA_KIELLETYT_RE`).

Ketju:
1. `claude-tarkastaja.timer` ajaa 10 minuutin välein komennon `python3 -m claudejono.tarkastaja kierros` rootina.
2. Ohjelma ohittaa PR:t, jotka eivät muutenkaan kelpaa automergeen, joten tarkastusta ei kuluteta niihin.
3. Malli (oletuksena Opus, tilauksesta) arvioi diffin erillisenä käyttäjänä `tarkastaja` ilman työkaluja.
4. Ohjelma kirjoittaa PR:ään kommentin, jonka lopussa on merkki `riippumaton-tarkastus v1 sha=... paatos=...`.
5. Kommentti käynnistää Automerge-työnkulun. Se kytkee auto-mergen vain paatos=HYVAKSYTTY-merkinnälle ja vain samaan commitiin (`--match-head-commit`).

Hylätyt jonoon: itsesuunnittelu lukee tarkastajan lokista (`tarkastukset.jsonl`, sama kone) PR:t, joiden uusin päätös on HYLATTY (enintään 7 pv vanha, 10 kpl), ja ehdottaa niille korjaustehtävän (`suunnittelu.md`). Kehotteeseen viedään vain repo, numero ja commit, ei lokin tekstiä. Korjaustehtävä noudattaa samaa päivärajaa ja painopistesääntöä kuin muut tehtävät, eikä se saa pushata muuhun kuin kyseisen PR:n haaraan. Lokin rivi, jonka kentät ovat väärää tyyppiä tai joka on liian syvään sisäkkäinen, ohitetaan ja kirjataan virhetyypin nimellä (TypeError, RecursionError). Rajatut jäävät Tonylle.

PR-avaaja: sama kierros avaa ensin botin tunnuksella PR:n jokaiselle Tonyn repon haaralle `korjaus/<nimi>`, jolla ei ole vielä PR:ää (ei myöskään suljettua). Näihin haaroihin pushaavat vain Tony ja pilvi-Claude. Enintään 10 avausta vuorokaudessa. Pois päältä: `CLAUDEJONO_PR_AVAAJA=0`.

Rajat: 40 tarkastusta vuorokaudessa, 6 per PR ja diff enintään 150 kt. Isompi diff on Tonylle. Kaikki epäselvä on Tonylle.

Käyttöönotto (Tony, kerran, CT115):
```
useradd --system --create-home --home-dir /var/lib/tarkastaja --shell /bin/bash tarkastaja
runuser -u tarkastaja -- bash -c 'curl -fsSL https://claude.ai/install.sh | bash'
runuser -u tarkastaja -- /var/lib/tarkastaja/.local/bin/claude
```
Viimeinen komento avaa Clauden. Kirjaudu `/login`-komennolla samalla tilillä kuin claudejono ja poistu `/exit`-komennolla. Sen jälkeen:
```
cd /opt/agentti-pohja/claudejono/systemd
cp claude-tarkastaja.service.mall /etc/systemd/system/claude-tarkastaja.service
cp claude-tarkastaja.timer.mall /etc/systemd/system/claude-tarkastaja.timer
systemctl daemon-reload
cd /opt/agentti-pohja && python3 -m claudejono.tarkastaja kierros --kuiva
systemctl enable --now claude-tarkastaja.timer
```
Kuiva-ajo listaa tarkastettavat PR:t ajamatta mallia. Loki on tiedostossa `/var/lib/claude-jono/tarkastukset.jsonl`. Jos PR ei kelpaa tarkastukseen rakennesyystä, lokiin tulee yksi rivi per head-commit: `{"repo", "pr", "tulos": "OHITETTU", "syyt": [...], "sha", "aika"}`. Rivi ei kuluta tarkastusta eikä nosta hälytystä. Jos syyt muuttuvat ilman uutta committia, uutta riviä ei tule.
Peruutus: `systemctl disable --now claude-tarkastaja.timer`. Ilman tarkastajaa mikään ei yhdisty automaattisesti.

## Tehtävän tarkastus ennen ajoa
Ajuri tarkistaa tehtävätiedoston ennen mallin kutsua (`tarkista_tehtava`). Vaaditaan rivit `Hyöty:`, `Valmis kun`, `Pisteet:` (hyöty, varmuus, vaiva) tai `Mittari:` sekä 2.11.2026 alkaen `Todennus:`. Kelloportti (`vasta klo`, `aja vasta`) hylätään. Passiivi (`ajetaan vasta`, `tehdään vasta`) on kelloportti vain, kun sanaa vasta seuraa aika (esim. `klo`, numero, `huomenna`, viikonpäivä). Suunnitelman ehto, kuten ”vaihto tehdään vasta, kun …”, ei siis hylkää tehtävää. Hylätty tehtävä saa tiedoston `tulokset/<nimi>.md` tilalla `HYLATTY` ja syiden luettelolla. Mallia ei kutsuta, ja ajuri jatkaa seuraavaan tehtävään.
