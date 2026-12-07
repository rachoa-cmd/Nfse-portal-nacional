#!/usr/bin/env bash
# Instalação do sistema NFS-e Nacional num servidor Ubuntu 24.04 (ex.: AWS Lightsail).
#
# Uso (no terminal do servidor):
#   curl -fsSL https://raw.githubusercontent.com/rachoa-cmd/Nfse-portal-nacional/main/deploy/instalar-servidor.sh | sudo bash -s -- SEU-ENDERECO.duckdns.org
#
# Opcional: ... -- ENDERECO USUARIO SENHA  (sem eles: usuário "admin" e senha gerada, exibida no fim).
# Não exige digitação (funciona no terminal do navegador pelo celular). Pode ser rodado de
# novo sem perder dados (atualiza o código e mantém banco, certificado e backups).
set -euo pipefail

REPO_URL="${NFSE_REPO_URL:-https://github.com/rachoa-cmd/Nfse-portal-nacional.git}"
APP_DIR=/opt/nfse
DATA_DIR=/var/lib/nfse
ENV_FILE=/etc/nfse.env
DOMINIO="${1:-}"

# registra toda a saída em /var/log/nfse-instalacao.log (útil quando roda como launch script)
exec > >(tee -a /var/log/nfse-instalacao.log) 2>&1
echo "Início: $(date)"

ok()    { echo -e "\e[32m✔ $*\e[0m"; }
aviso() { echo -e "\e[33m! $*\e[0m"; }
erro()  { echo -e "\e[31m✘ $*\e[0m"; exit 1; }
passo() { echo; echo -e "\e[1m== $* ==\e[0m"; }

[ "$(id -u)" -eq 0 ] || erro "Rode com sudo (veja o comando no topo do script)."
[ -n "$DOMINIO" ] || erro "Informe o endereço. Ex.: ... | sudo bash -s -- criativo-nfse.duckdns.org"
DOMINIO="$(echo "$DOMINIO" | tr 'A-Z' 'a-z' | sed 's#^https\?://##; s#/.*##')"

passo "1/8 Conferindo o endereço $DOMINIO"
IP_SERVIDOR="$(curl -4 -fsS --max-time 10 https://checkip.amazonaws.com || true)"
IP_DNS="$(getent ahostsv4 "$DOMINIO" 2>/dev/null | awk 'NR==1{print $1}' || true)"
echo "IP público deste servidor: ${IP_SERVIDOR:-desconhecido}"
echo "IP do endereço $DOMINIO:   ${IP_DNS:-não encontrado}"
if [ -n "$IP_SERVIDOR" ] && [ "$IP_SERVIDOR" = "$IP_DNS" ]; then
  ok "O endereço aponta para este servidor."
else
  aviso "O endereço ainda não aponta para este servidor. A instalação continua,"
  aviso "mas o HTTPS só funciona depois que o DuckDNS estiver com o IP certo."
fi

passo "2/8 Usuário e senha de acesso ao sistema"
# Sem digitação: usuário = 2º argumento (padrão "admin"); senha = 3º argumento ou gerada.
SENHA_GERADA=0
if [ -f "$ENV_FILE" ] && grep -q '^NFSE_USUARIO=' "$ENV_FILE" && [ -z "${2:-}" ]; then
  ok "Login já configurado em instalação anterior (mantido)."
  NOVO_LOGIN=0
else
  NOVO_LOGIN=1
  NFSE_USUARIO="${2:-admin}"
  NFSE_SENHA="${3:-}"
  if [ -z "$NFSE_SENHA" ]; then
    NFSE_SENHA="$(python3 -c "import secrets;a='ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789';print(''.join(secrets.choice(a) for _ in range(12)))")"
    SENHA_GERADA=1
  elif [[ "$NFSE_SENHA" == *[\'\"\\\ $]* ]] || [ "${#NFSE_SENHA}" -lt 8 ]; then
    erro "Senha inválida: mínimo 8 caracteres, sem aspas, barra invertida, cifrão ou espaços."
  fi
  ok "Usuário de acesso: $NFSE_USUARIO"
fi

passo "3/8 Atualizando o Ubuntu e instalando componentes (alguns minutos)"
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
apt-get -o DPkg::Lock::Timeout=900 update -q
apt-get -o DPkg::Lock::Timeout=900 -y -q -o Dpkg::Options::=--force-confold upgrade
apt-get -o DPkg::Lock::Timeout=900 install -y -q python3 python3-venv python3-pip git caddy unattended-upgrades
ok "Componentes instalados (atualizações automáticas de segurança ativadas)."

# memória extra (swap) para servidores pequenos
if ! swapon --show | grep -q . ; then
  MEM_MB=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
  if [ "$MEM_MB" -lt 2000 ]; then
    fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
    grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    ok "Swap de 1 GB criado."
  fi
fi

passo "4/8 Testando a conexão com a Sefin Nacional"
for H in sefin.producaorestrita.nfse.gov.br sefin.nfse.gov.br; do
  SAIDA="$(timeout 20 openssl s_client -connect "$H:443" -servername "$H" -verify_return_error </dev/null 2>&1 || true)"
  if echo "$SAIDA" | grep -q "Verify return code: 0"; then
    ok "$H: conexão OK e certificado do servidor reconhecido."
  elif echo "$SAIDA" | grep -q "CONNECTED"; then
    aviso "$H: conectou, mas o certificado da Sefin não foi validado pelo Ubuntu."
    aviso "   $(echo "$SAIDA" | grep 'Verify return code' | head -1)"
    aviso "   Será preciso instalar a cadeia ICP-Brasil (me mande esta mensagem)."
  else
    aviso "$H: não foi possível conectar a partir deste servidor."
  fi
done

passo "5/8 Baixando o sistema"
id nfse >/dev/null 2>&1 || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin nfse
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch -q origin && git -C "$APP_DIR" reset -q --hard origin/HEAD
  ok "Código atualizado."
else
  rm -rf "$APP_DIR"
  git clone -q "$REPO_URL" "$APP_DIR"
  ok "Código baixado em $APP_DIR."
fi
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
mkdir -p "$DATA_DIR" "$APP_DIR/backups"
chown -R nfse:nfse "$DATA_DIR" "$APP_DIR/backups"
chmod 700 "$DATA_DIR" "$APP_DIR/backups"
ok "Dependências instaladas."

passo "6/8 Configurando o serviço"
if [ "$NOVO_LOGIN" -eq 1 ]; then
  umask 077
  cat > "$ENV_FILE" <<EOF
NFSE_USUARIO=$NFSE_USUARIO
NFSE_SENHA=$NFSE_SENHA
NFSE_DATA_DIR=$DATA_DIR
NFSE_HOST=127.0.0.1
NFSE_PORTA=5000
EOF
  umask 022
fi
grep -q '^NFSE_COOKIE_SEGURO=' "$ENV_FILE" || echo "NFSE_COOKIE_SEGURO=1" >> "$ENV_FILE"
chmod 600 "$ENV_FILE"

cat > /etc/systemd/system/nfse.service <<EOF
[Unit]
Description=Sistema NFS-e Nacional
After=network-online.target
Wants=network-online.target

[Service]
User=nfse
Group=nfse
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$APP_DIR/.venv/bin/waitress-serve --listen=127.0.0.1:5000 --threads=4 app:app
Restart=always
RestartSec=3
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=$DATA_DIR $APP_DIR/backups
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/nfse-backup.service <<EOF
[Unit]
Description=Backup diário do sistema NFS-e

[Service]
Type=oneshot
User=nfse
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$APP_DIR/.venv/bin/python backup.py
EOF

cat > /etc/systemd/system/nfse-backup.timer <<EOF
[Unit]
Description=Backup diário do sistema NFS-e (02:30)

[Timer]
OnCalendar=*-*-* 02:30:00 America/Sao_Paulo
Persistent=true

[Install]
WantedBy=timers.target
EOF

# atualização automática: a cada 15 min verifica se há versão nova no GitHub
cat > /etc/systemd/system/nfse-atualizar.service <<EOF
[Unit]
Description=Atualização automática do sistema NFS-e (GitHub)
After=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/bash $APP_DIR/deploy/auto-atualizar.sh
EOF

cat > /etc/systemd/system/nfse-atualizar.timer <<EOF
[Unit]
Description=Verifica atualizações do sistema NFS-e a cada 15 minutos

[Timer]
OnBootSec=5min
OnUnitActiveSec=15min
RandomizedDelaySec=60

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable -q --now nfse.service nfse-backup.timer nfse-atualizar.timer
systemctl restart nfse.service
sleep 3
if curl -fsS -o /dev/null -u "x:x" http://127.0.0.1:5000/ 2>/dev/null || \
   [ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:5000/)" = "401" ]; then
  ok "Sistema rodando (com login)."
else
  journalctl -u nfse -n 30 --no-pager || true
  erro "O sistema não iniciou. Mande o texto acima."
fi

passo "7/8 Configurando HTTPS para $DOMINIO"
cat > /etc/caddy/Caddyfile <<EOF
$DOMINIO {
	encode gzip
	reverse_proxy 127.0.0.1:5000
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
EOF
caddy fmt --overwrite /etc/caddy/Caddyfile >/dev/null 2>&1 || true
systemctl enable -q caddy
systemctl reload caddy 2>/dev/null || systemctl restart caddy
ok "HTTPS configurado (o certificado é emitido automaticamente em até 1 minuto)."

passo "8/8 Atualizações automáticas de segurança"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<EOF
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
ok "Pronto."

echo
echo "==============================================================="
echo "  Instalação concluída!"
echo "  Acesse:  https://$DOMINIO"
if [ "$NOVO_LOGIN" -eq 1 ]; then
  echo "  Usuário: $NFSE_USUARIO"
  echo "  Senha:   $NFSE_SENHA"
  [ "$SENHA_GERADA" -eq 1 ] && echo "  (senha gerada agora: anote em local seguro)"
else
  echo "  Entre com o usuário e a senha já configurados."
fi
echo "  Depois de entrar, cadastre as outras pessoas em Usuários — cada uma com a própria senha."
echo "  Esta senha de administrador continua valendo como acesso de recuperação."
echo
echo "  Comandos úteis:"
echo "    sudo systemctl status nfse        (situação do sistema)"
echo "    sudo journalctl -u nfse -n 50     (últimas mensagens)"
echo "    sudo bash $APP_DIR/deploy/atualizar.sh   (atualizar agora; também é automático a cada 15 min)"
echo "==============================================================="
