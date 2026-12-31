#!/bin/bash
# Asentaa OWASP ZAP (headless) JO OLEMASSA olevaan ajokonttiin (CT128).
# ZAP ei ole Debianin apt-paketti, joten sitä EI haeta kontin apt-ikkunasta kuten nikto/sqlmap:
#   tarball haetaan ISÄNNÄLLÄ (isännällä on internet), sha256 tarkistetaan, ja se työnnetään
#   konttiin `pct push`illa -> konttiin EI avata uutta ulosverkkoa. Java (default-jre-headless)
#   asennetaan kontin apt-ikkunasta (sama nft-koneisto kuin luo-ajokontti.sh/lisaa-skannerit.sh).
#   Snapshot otetaan ennen muutosta. Eristys todennetaan lopuksi (ei internetia).
#
# Kaytto: bash lisaa-zap.sh [--asetukset TIEDOSTO] --ajo CT --kuiva|--aja
# Asetukset (oletus $AIVO_KONTIT_DIR/asetukset): AJOSILTA AJO_IP NIMIPALVELIN INTERNET_TESTI.
#   Valinnaiset: NFT_TAULU (aivo_ajoverkko), NFT_ASENNUS (asennus), IKKUNA (1h), SNAP,
#   ZAP_VERSIO (2.17.0), ZAP_SHA256, ZAP_URL, JAVA_PAKETTI (default-jre-headless).
# Versio pinnataan (sovellusversiot pinnataan). Edellyttaa: luo-ajoverkko.sh + luo-ajokontti.sh ajettu
#   ja kontti olemassa (tarkista_olemassa). Ei luo konttia, ei kayttaja- eika verkkomuutoksia.
set -euo pipefail
. "$(dirname "$0")/yhteiset.sh"

CT=""; TILA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --ajo) CT=${2:-}; shift 2 ;;
    --kuiva|--aja) TILA=$1; shift ;;
    --asetukset) ASETUKSET=${2:-}; [ -n "$ASETUKSET" ] || parametrivirhe "--asetukset vaatii tiedoston"; shift 2 ;;
    *) echo "tuntematon: $1"; exit 2 ;;
  esac
done
[ -n "$CT" ] || parametrivirhe "anna --ajo CT (esim. --ajo 128)"
lue_asetukset
tarkista_ct_numero "$CT"
: "${AJOSILTA:?AJOSILTA puuttuu}" "${AJO_IP:?AJO_IP puuttuu}"
[[ $AJO_IP =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]] || { echo "AJO_IP muotoa a.b.c.d/nn"; exit 2; }
IP=${AJO_IP%/*}
vaadi_osoite NIMIPALVELIN
vaadi_osoite INTERNET_TESTI
IKKUNA=${IKKUNA:-1h}
JAVA_PAKETTI=${JAVA_PAKETTI:-default-jre-headless}
ZAP_VERSIO=${ZAP_VERSIO:-2.17.0}
ZAP_TIEDOSTO="ZAP_${ZAP_VERSIO}_Linux.tar.gz"
ZAP_URL=${ZAP_URL:-https://github.com/zaproxy/zaproxy/releases/download/v${ZAP_VERSIO}/${ZAP_TIEDOSTO}}
# Pinnattu sha256 (ZAP 2.17.0 Linux tar.gz, GitHub-julkaisu 2025-12-15). Vaihdettaessa versiota paivita tama.
ZAP_SHA256=${ZAP_SHA256:-efe799aaa3627db683b43f00c9c210aea0b75c00cc8f0a0f0434d12bb3ddde5a}
SNAP=${SNAP:-ennen-zap-$(date +%Y%m%d-%H%M%S)}

aloita lisaa-zap

IKKUNA_AUKI=""
sulje_ikkuna() {
  [ -n "$IKKUNA_AUKI" ] || return 0
  IKKUNA_AUKI=""
  if [ -n "$KUIVA" ]; then
    echo "KUIVA + nft delete element inet $NFT_TAULU $NFT_ASENNUS { $IP }"
  else
    nft delete element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $IP }" 2>/dev/null \
      && echo "OK asennusikkuna suljettu" \
      || echo "OK asennusikkuna oli jo vanhentunut"
  fi
}
SNAP_OTETTU=""
trap 'r=$?; sulje_ikkuna; if [ "$r" != 0 ] && [ -n "$SNAP_OTETTU" ]; then echo "HUOM: ajo keskeytyi (rc=$r). Peruutus tarvittaessa: pct rollback '"$CT"' '"$SNAP"'"; fi; lopeta_loki; exit $r' EXIT

echo "== 1 tarkistukset (vain luku)"
tarkista_olemassa "$CT"
tarkista_lukko "$CT"
tarkista_config "$CT" "$AJOSILTA"
tarkista_nft
if voi_tarkistaa "joukko $NFT_ASENNUS"; then
  nft list set inet "$NFT_TAULU" "$NFT_ASENNUS" >/dev/null 2>&1 \
    || virhe "joukkoa $NFT_ASENNUS ei ole taulussa $NFT_TAULU"
  echo "OK joukko $NFT_ASENNUS"
  grep -qE "ip daddr ${NIMIPALVELIN//./\\.} udp dport 53 " <<<"$(nft list table inet "$NFT_TAULU")" \
    || virhe "taulu $NFT_TAULU ei salli nimipalvelinta $NIMIPALVELIN:53 - NIMIPALVELIN eri kuin luo-ajoverkko.sh:n ajossa"
  echo "OK taulu sallii nimipalvelimen $NIMIPALVELIN:53"
fi

echo "== 2 snapshot (peruutuspiste)"
if voi_tarkistaa "snapshot $SNAP"; then
  snapshot_on "$CT" "$SNAP" && virhe "snapshot $SNAP on jo olemassa"
fi
aja pct snapshot "$CT" "$SNAP" --description "ennen ZAP-asennusta (lisaa-zap.sh)"
[ -n "$KUIVA" ] || SNAP_OTETTU=1

echo "== 3 ZAP-tarballin haku ISANNALLA + sha256 (ei kontin verkkoa)"
HOSTTMP="$AIVO_KONTIT_DIR/zap"
aja mkdir -p "$HOSTTMP"
aja curl -fL --retry 3 --connect-timeout 20 --max-time 600 -o "$HOSTTMP/$ZAP_TIEDOSTO" "$ZAP_URL"
if [ -z "$KUIVA" ]; then
  if ! echo "$ZAP_SHA256  $HOSTTMP/$ZAP_TIEDOSTO" | sha256sum -c -; then
    rm -f "$HOSTTMP/$ZAP_TIEDOSTO"
    virhe "ZAP-tarballin sha256 ei tasma (odotettu $ZAP_SHA256); viallinen lataus poistettu"
  fi
  echo "OK ZAP sha256 tasmaa ($ZAP_VERSIO)"
else
  echo "KUIVA: sha256 -c $ZAP_SHA256 (ohitettu, ei ladattu)"
fi

echo "== 4 kontti kaynnissa"
if voi_tarkistaa "CT$CT tila"; then
  if ! pct status "$CT" | grep -q 'status: running'; then aja pct start "$CT"; fi
fi
odota_verkko "$CT"

echo "== 5 Java apt-ikkunasta ($IKKUNA): $JAVA_PAKETTI"
IKKUNA_AUKI=1
aja nft add element inet "$NFT_TAULU" "$NFT_ASENNUS" "{ $IP timeout $IKKUNA }"
aja pct exec "$CT" -- env DEBIAN_FRONTEND=noninteractive apt-get update
aja pct exec "$CT" -- env DEBIAN_FRONTEND=noninteractive \
  apt-get install -y --no-install-recommends "$JAVA_PAKETTI"
aja pct exec "$CT" -- sh -c 'if dpkg -s sudo >/dev/null 2>&1; then DEBIAN_FRONTEND=noninteractive apt-get purge -y sudo; fi'
aja pct exec "$CT" -- apt-get clean
sulje_ikkuna

echo "== 6 ZAP konttiin (pct push) ja purku /opt:iin"
aja pct push "$CT" "$HOSTTMP/$ZAP_TIEDOSTO" /root/zap.tgz
aja pct exec "$CT" -- sh -c 'set -e; cd /opt; rm -rf zap ZAP_*; tar xzf /root/zap.tgz; d=$(ls -d ZAP_* 2>/dev/null | head -n1); [ -n "$d" ] || { echo "VIRHE: purkukansiota ei loytynyt"; exit 1; }; mv "$d" zap; rm -f /root/zap.tgz; test -x /opt/zap/zap.sh'
# Siivoa isannan tarball (ei jateta turhaa tilaa).
aja rm -f "$HOSTTMP/$ZAP_TIEDOSTO"

echo "== 7 todennus"
if [ -z "$KUIVA" ]; then
  tarkista_config "$CT" "$AJOSILTA"
  if tcp_kontista "$CT" "$INTERNET_TESTI" 443; then virhe "internet auki ikkunan jalkeen"; fi
  echo "OK ei internetia ikkunan sulkemisen jalkeen ($INTERNET_TESTI:443 estetty)"
  if pct exec "$CT" -- sh -c 'command -v sudo >/dev/null 2>&1'; then virhe "sudo asennettu"; fi
  echo "OK ei sudoa"
  # ZAP tarvitsee Javan; ei kayynnisteta koko ZAPia (se yrittaisi paivittaa lisaosia verkosta, jota ei ole).
  pct exec "$CT" -- sh -c 'java -version 2>&1 | head -n1' || virhe "java puuttuu"
  pct exec "$CT" -- test -x /opt/zap/zap.sh || virhe "/opt/zap/zap.sh puuttuu"
  echo "OK ZAP asennettu: /opt/zap/zap.sh (versio $ZAP_VERSIO), java laytyy"
else
  echo "KUIVA: tarkista_olemassa/lukko/config/nft, snapshot $SNAP, haku+sha256, Java apt-ikkunasta, pct push + purku /opt/zap, eristystodennus ($INTERNET_TESTI:443 estetty)"
fi
echo "== valmis: ZAP (headless) asennettu CT$CT, eristys palautettu. Peruutus: pct rollback $CT $SNAP"
