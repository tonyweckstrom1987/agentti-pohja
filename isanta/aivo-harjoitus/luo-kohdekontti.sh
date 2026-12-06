#!/bin/bash
# Luo Aivon kohdekontin (suunnitelma aivo-oppimistiimi-rakennus.md 1).
# Kaytto: bash luo-kohdekontti.sh [--asetukset TIEDOSTO] --kohde CT --kuiva|--aja
# Asetukset (oletus $AIVO_KONTIT_DIR/asetukset, malli asetukset.esimerkki): KOHDESILTA KOHDE_IP
#   KOHDE_GW INTERNET_TESTI. Ymparistomuuttuja voittaa tiedoston arvon.
# Harjoitussovellus: OWASP Juice Shop (MIT-lisenssi), tarkoituksella haavoittuva.
# Kontti ei saa internetia koskaan: isanta lataa Node.js:n ja Juice Shopin,
# tarkistaa sha256-tiivisteet ja siirtaa paketit konttiin (pct push).
# Edellyttaa: luo-ajoverkko.sh ajettu (silta + nft-taulu).
set -euo pipefail
. "$(dirname "$0")/yhteiset.sh"

CT=""; TILA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --kohde) CT=${2:-}; shift 2 ;;
    --kuiva|--aja) TILA=$1; shift ;;
    --asetukset) ASETUKSET=${2:-}; [ -n "$ASETUKSET" ] || parametrivirhe "--asetukset vaatii tiedoston"; shift 2 ;;
    *) echo "tuntematon: $1"; exit 2 ;;
  esac
done
lue_asetukset
tarkista_ct_numero "$CT"
: "${KOHDESILTA:?KOHDESILTA puuttuu}" "${KOHDE_IP:?KOHDE_IP puuttuu}" "${KOHDE_GW:?KOHDE_GW puuttuu}"
[[ $KOHDE_IP =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$ ]] || { echo "KOHDE_IP muotoa a.b.c.d/nn"; exit 2; }
vaadi_osoite INTERNET_TESTI
LEVY_GT=${LEVY_GT:-8}
SOVELLUS_PORTTI=${SOVELLUS_PORTTI:-3000}
# Versiot ja tiivisteet: GitHubin julkaisun digest ja nodejs.org SHASUMS256.txt (luettu 5.12.2026).
# Tarkista ennen ajoa, ja vaihda tarvittaessa ymparistomuuttujilla.
JS_VERSIO=${JS_VERSIO:-20.5.0}
JS_URL=${JS_URL:-https://github.com/juice-shop/juice-shop/releases/download/v$JS_VERSIO/juice-shop-${JS_VERSIO}_node22_linux_x64.tgz}
JS_SHA256=${JS_SHA256:-575002323d9b26d543d713f09998830ff540fe59c041acb66dad631b23f9c210}
NODE_VERSIO=${NODE_VERSIO:-v22.23.5}
NODE_URL=${NODE_URL:-https://nodejs.org/dist/$NODE_VERSIO/node-$NODE_VERSIO-linux-x64.tar.gz}
NODE_SHA256=${NODE_SHA256:-c54118104acc524633b5abe106bbf44a53126ec8b4e5fa105cb92b5d7de8a1a1}
LATAUS="$AIVO_KONTIT_DIR/lataukset"

aloita luo-kohdekontti
LUOTU=""
trap 'r=$?; if [ $r != 0 ] && [ -n "$LUOTU" ]; then kesken_jaanyt "$CT"; fi; lopeta_loki; exit $r' EXIT

# Lataa tiedoston isannalle, tarkistaa tiivisteen ja polut.
lataa() {
  local url=$1 sha=$2 nimi f
  nimi=$(basename "$url")
  f="$LATAUS/$nimi"
  if [ -n "$KUIVA" ]; then
    echo "KUIVA + curl -fL --proto =https -o $f.osittain $url"
    echo "KUIVA + sha256sum -c ($sha)"
    return 0
  fi
  mkdir -p "$LATAUS"; chmod 700 "$LATAUS"
  if [ ! -e "$f" ]; then
    curl -fsSL --proto '=https' --max-time 600 -o "$f.osittain" "$url" \
      || virhe "lataus epaonnistui: $nimi"
    echo "$sha  $f.osittain" | sha256sum -c --quiet \
      || virhe "tiiviste ei tasmaa: $nimi (tiedosto jai nimella $f.osittain)"
    mv "$f.osittain" "$f"
  fi
  echo "$sha  $f" | sha256sum -c --quiet || virhe "tiiviste ei tasmaa: $f"
  if tar -tzf "$f" | grep -qE '^/|(^|/)\.\.(/|$)'; then
    virhe "paketissa $nimi on absoluuttinen polku tai .."
  fi
  echo "OK $nimi sha256 ja polut"
}

echo "== 1 tarkistukset (vain luku)"
tarkista_vapaa "$CT"
tarkista_tallennus
tarkista_silta "$KOHDESILTA" "$KOHDE_GW" "$CT"
tarkista_nft
valitse_pohja

echo "== 2 lataukset isannalle"
lataa "$NODE_URL" "$NODE_SHA256"
lataa "$JS_URL" "$JS_SHA256"
NODE_F="$LATAUS/$(basename "$NODE_URL")"
JS_F="$LATAUS/$(basename "$JS_URL")"

echo "== 3 luonti (ei nimipalvelinta, ei internetia)"
aja pct create "$CT" "local:vztmpl/$POHJA" \
  --hostname aivo-kohde --unprivileged 1 --onboot 0 \
  --cores 2 --memory 2048 --swap 512 \
  --rootfs "$TALLENNUS:$LEVY_GT" \
  --net0 "name=eth0,bridge=$KOHDESILTA,ip=$KOHDE_IP,gw=$KOHDE_GW,firewall=0" \
  --nameserver 127.0.0.1 --searchdomain aivo-kohde.invalid \
  --description "Aivon kohdekontti: OWASP Juice Shop (MIT), tarkoituksella haavoittuva, ei internetia"
LUOTU=1
[ -n "$KUIVA" ] || tarkista_config "$CT" "$KOHDESILTA"
aja pct start "$CT"
odota_verkko "$CT"

echo "== 4 asennus ilman verkkoa"
aja pct exec "$CT" -- install -d -m 0700 /root/asennus
aja pct push "$CT" "$NODE_F" /root/asennus/node.tar.gz
aja pct push "$CT" "$JS_F" /root/asennus/juice-shop.tgz
aja pct exec "$CT" -- sh -c '
  set -e
  install -d -m 0755 /opt/node /opt/juice-shop
  tar -xzf /root/asennus/node.tar.gz -C /opt/node --strip-components=1 --no-same-owner
  tar -xzf /root/asennus/juice-shop.tgz -C /opt/juice-shop --strip-components=1 --no-same-owner
  id juice >/dev/null 2>&1 || useradd --system --home-dir /opt/juice-shop --shell /usr/sbin/nologin juice
  chown -R juice:juice /opt/juice-shop
  passwd -l root >/dev/null
  rm -f /root/asennus/node.tar.gz /root/asennus/juice-shop.tgz
  /opt/node/bin/node --version'
# Ei nimiavaruusasetuksia (ProtectSystem, PrivateTmp): unprivileged ilman nestingia kaatuisi 226/NAMESPACE.
YKSIKKO=$(mktemp)
cat > "$YKSIKKO" <<EOF
[Unit]
Description=OWASP Juice Shop (harjoituskohde, MIT)
After=network.target

[Service]
User=juice
Group=juice
WorkingDirectory=/opt/juice-shop
Environment=PORT=$SOVELLUS_PORTTI
ExecStart=/opt/node/bin/node build/app.js
Restart=on-failure
NoNewPrivileges=yes

[Install]
WantedBy=multi-user.target
EOF
aja pct push "$CT" "$YKSIKKO" /etc/systemd/system/juice-shop.service --perms 0644
rm -f "$YKSIKKO"
aja pct exec "$CT" -- sh -c 'for s in ssh.service ssh.socket postfix.service; do systemctl disable --now "$s" 2>/dev/null || true; done'
aja pct exec "$CT" -- systemctl daemon-reload
aja pct exec "$CT" -- systemctl enable --now juice-shop.service

echo "== 5 tarkistukset"
if [ -z "$KUIVA" ]; then
  tarkista_config "$CT" "$KOHDESILTA"
  ok=""
  for _ in $(seq 1 30); do
    if pct exec "$CT" -- /opt/node/bin/node -e '
      require("http").get("http://127.0.0.1:" + process.argv[1] + "/", r => process.exit(r.statusCode === 200 ? 0 : 1))
        .on("error", () => process.exit(1))' "$SOVELLUS_PORTTI"; then ok=1; break; fi
    sleep 4
  done
  [ -n "$ok" ] || virhe "Juice Shop ei vastannut 120 s:ssa (journalctl -u juice-shop kontissa)"
  echo "OK Juice Shop vastaa 200 portissa $SOVELLUS_PORTTI"
  if tcp_kontista "$CT" "$INTERNET_TESTI" 443; then virhe "kohdekontista paasee internetiin"; fi
  echo "OK kohdekontista ei internetia ($INTERNET_TESTI:443 estetty)"
  if pct exec "$CT" -- sh -c 'command -v sudo' >/dev/null; then virhe "sudo asennettu"; fi
  echo "OK ei sudoa"
else
  echo "KUIVA: tarkista_config, Juice Shop 200, $INTERNET_TESTI:443 estetty, ei sudoa"
fi

echo "== 6 pysaytys (puhdas.sh ottaa tilannekuvan pysaytetysta)"
pysayta "$CT"
echo "== valmis CT$CT, loki $LOKI"
