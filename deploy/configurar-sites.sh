#!/usr/bin/env bash
# Gera o Caddyfile: sistema NFS-e + sites estáticos de sites/sites.conf. Só recarrega o Caddy se mudou.
#   sudo bash /opt/nfse/deploy/configurar-sites.sh [DOMINIO-DO-SISTEMA]
set -euo pipefail
APP_DIR=${NFSE_APP_DIR:-/opt/nfse}
CADDY=${NFSE_CADDYFILE:-/etc/caddy/Caddyfile}
DOM_FILE=${NFSE_DOMINIO_FILE:-/etc/nfse.dominio}
CONF="$APP_DIR/sites/sites.conf"

if [ -n "${1:-}" ]; then echo "$1" > "$DOM_FILE"; fi
if [ ! -s "$DOM_FILE" ]; then  # instalações antigas: lê o domínio do Caddyfile atual
  awk 'NF && $1 !~ /^#/ {print $1; exit}' "$CADDY" > "$DOM_FILE"
fi
DOMINIO=$(tr -d '[:space:]' < "$DOM_FILE")
[[ "$DOMINIO" =~ ^[a-z0-9.-]+$ ]] || { echo "Domínio do sistema inválido: '$DOMINIO'"; exit 1; }

CAMINHOS="" ; DOMINIOS=""
if [ -f "$CONF" ]; then
  while read -r pasta endereco _; do
    [[ -z "${pasta:-}" || "$pasta" == \#* ]] && continue
    if ! [[ "$pasta" =~ ^[a-z0-9_-]+$ ]] || [ ! -f "$APP_DIR/sites/$pasta/index.html" ]; then
      echo "Ignorando '$pasta': pasta inválida ou sem index.html"; continue; fi
    if [[ "$endereco" =~ ^/[a-z0-9_-]+$ ]]; then
      CAMINHOS+="	redir $endereco $endereco/ 308
	handle_path $endereco/* {
		root * $APP_DIR/sites/$pasta
		file_server
	}
"
    elif [[ "$endereco" =~ ^[a-z0-9-]+(\.[a-z0-9-]+)+$ ]] && [ "$endereco" != "$DOMINIO" ]; then
      DOMINIOS+="
$endereco {
	encode gzip
	root * $APP_DIR/sites/$pasta
	file_server
	header {
		Strict-Transport-Security \"max-age=31536000\"
		X-Content-Type-Options nosniff
		Referrer-Policy strict-origin-when-cross-origin
	}
}
"
    else
      echo "Ignorando endereço inválido: '$endereco'"
    fi
  done < "$CONF"
fi

NOVO=$(mktemp)
cat > "$NOVO" <<CADDY
$DOMINIO {
	encode gzip
$CAMINHOS	handle {
		reverse_proxy 127.0.0.1:5000
	}
	header {
		Strict-Transport-Security "max-age=31536000"
		X-Content-Type-Options nosniff
		X-Frame-Options DENY
		Referrer-Policy no-referrer
	}
	request_body {
		max_size 3MB
	}
}
$DOMINIOS
CADDY
caddy fmt --overwrite "$NOVO" >/dev/null 2>&1 || true
if [ -f "$CADDY" ] && cmp -s "$NOVO" "$CADDY"; then rm -f "$NOVO"; exit 0; fi
if ! caddy validate --adapter caddyfile --config "$NOVO" >/dev/null 2>&1; then
  echo "Configuração nova do Caddy inválida; mantendo a atual."; rm -f "$NOVO"; exit 1
fi
cp "$CADDY" "$CADDY.anterior" 2>/dev/null || true
install -m 644 "$NOVO" "$CADDY"; rm -f "$NOVO"
systemctl reload caddy 2>/dev/null || systemctl restart caddy
echo "Caddy atualizado: $DOMINIO$( [ -n "$DOMINIOS$CAMINHOS" ] && echo ' + sites')"
