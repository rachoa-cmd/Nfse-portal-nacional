#!/usr/bin/env bash
# Atualiza o sistema para a versão mais recente do GitHub, mantendo dados e configuração.
#   sudo bash /opt/nfse/deploy/atualizar.sh
set -euo pipefail
APP_DIR=/opt/nfse
[ "$(id -u)" -eq 0 ] || { echo "Rode com sudo."; exit 1; }
echo "Fazendo backup antes de atualizar..."
systemctl start nfse-backup.service || true
git -C "$APP_DIR" fetch -q origin
git -C "$APP_DIR" reset -q --hard origin/HEAD
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
bash "$APP_DIR/deploy/configurar-sites.sh" || echo "Aviso: sites não reconfigurados."
systemctl restart nfse
sleep 2
systemctl is-active --quiet nfse && echo "✔ Sistema atualizado e rodando." || { journalctl -u nfse -n 30 --no-pager; exit 1; }
