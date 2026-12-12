# paivakatsaus

Paivakatsaus-agentti lukee Tonyn profiilin ja valmiit raportit (trendit-agentin out/-tiedostot, ideat/), tiivistaa ne mallilla
(deepseek-flash) ja lahettaa yhden Telegram-viestin. Kayttoonotto: DEPLOY.md. Katselmointi ja korjaukset: KATSELMOINTI.md.

## Ajo

    python3 -B run.py            # dry-run (oletus): ei mallia, ei lahetysta, ei lukkoa; tulostaa varaviestin
    python3 -B run.py --llm      # oikea malli (kuluttaa kulukattoa), viesti tulostetaan; ei lahetysta
    python3 -B run.py --send     # sisaltaa --llm; luo ehdotukset, lahettaa Telegramiin ja kirjoittaa paivan lukon

## Tiedostot
- config.py: lait (kulukatot, kutsuraja, malli, max_tokens, viestin katto, SALLITUT_POLUT, PAIVA_TZ) ja asetusten luku ymparistosta.
- run.py: ketju profiili -> collectors -> llm -> render -> proposals -> send. profiili.py, collectors.py, llm.py, render.py, proposals.py, send.py: osat.
- tests/: yksikkotestit (kaikki mockattu). systemd/: unit-tiedostot (ei asennettu). DEPLOY.md: asennusohje.
- arkisto/: kulukirjanpito (kulu.json) ja paivan lukot (*.sent, *.ilmoitus). ehdotukset/: PENDING-*-N.md ja numerolaskuri.txt. Ehdotusnumerot 1-9999 (kasvava laskuri, ei kierratysta); /hyvaksy N hyvaksyy yhden numeron, jossa on 1-4 numeroa (ei etunollia).
- paivakatsaus.log: ajoloki (ei sisaltoa; avaimet suodatetaan). profiili/: Tonyn profiili (ei versionhallintaan).

## Saannot (koodi on laki)
- Kulukatto 0.05 USD/pv ja 2.00 USD/kk, enintaan 3 LLM-kutsua/pv, max_tokens 3000, LLM-aikakatkaisu 120 s, viestin katto 2000 merkkia, malli deepseek-flash.
- Lukeminen vain SALLITUT_POLUT-hakemistoista. Paiva lasketaan aina PAIVA_TZ (Europe/Helsinki) mukaan, ei jarjestelman aikavyohykkeella.
- Naita ei muuteta ilman Tonyn nimenomaista lupaa (ks. /opt/agentscope/CLAUDE.md).

## Poistumiskoodit (run.py)

| Koodi | Merkitys | Toimi |
| --- | --- | --- |
| 0 | ok | - |
| 1 | virhe (asetus, profiili, collector, malli, lahetys tai ehdotukset epaonnistui; kirjanpito rikki) | katso lokin `virhekoodi=` ja stderr |
| 2 | kulukatto (paivan/kuukauden katto tai 3 kutsun raja tayttyi; mallia ei kutsuttu) | odota seuraavaa paivaa/kuukautta |
| 3 | viesti LAHETETTIIN, mutta lukkoa ei voitu kirjoittaa (`lukko_kirjoitus_epaonnistui`) | luo lukko kasin: `touch arkisto/YYYY-MM-DD.sent` (muuten uusi `--send` samana paivana lahettaa uudelleen) ja korjaa arkisto/-oikeudet |
| 64 | kayttovirhe (tuntematon lippu; argparse) | katso `python3 -B run.py --help` |

Koodi 2 tarkoittaa vain kulukattoa: argparse-kayttovirhe on erotettu koodiksi 64. Lahetysjarjestys on aina: lukon tarkistus, kirjoituskoe,
lahetys, lukon kirjoitus. Jos lahetys epaonnistuu, lukkoa ei luoda (uusi yritys sallittu); jos lukon kirjoitus epaonnistuu lahetyksen jalkeen,
virhe nakyy lokissa omalla koodillaan (`lukko_kirjoitus_epaonnistui`) ja ajo palauttaa 3.

## Asetukset (ymparistomuuttujat, ei koodissa)
TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, PROFIILI_POLKU (pitaa olla SALLITUT_POLUT-hakemistossa), LLM_BASE_URL, LLM_API_KEY.
Arvoja ei koskaan tulosteta tai kirjata. LLM_BASE_URL on LAN-http-osoite (LiteLLM); sen avainta ei kayteta muualla.
- komennot.py: Telegram-komentokasittelija (/hyvaksy N, /lista), oneshot + ajastin 2 min (systemd/paivakatsaus-komennot.*, EI asennettu). Vain omistajan yksityisviestit (chat.id ja from.id), offset arkisto/update_offset.txt tallennetaan ennen kasittelya (at-most-once), vain merkinta APPROVED. Ks. DEPLOY.md osio 10.
