#!/usr/bin/env bash
# Chamado pelo nfse-atualizar.timer: só atualiza quando há commit novo no GitHub.
set -euo pipefail
APP_DIR=/opt/nfse
git -C "$APP_DIR" fetch -q origin
LOCAL=$(git -C "$APP_DIR" rev-parse HEAD)
REMOTO=$(git -C "$APP_DIR" rev-parse origin/HEAD)
if [ "$LOCAL" = "$REMOTO" ]; then
  bash "$APP_DIR/deploy/configurar-sites.sh" || true   # aplica sites novos/alterados
  exit 0
fi
echo "Nova versão: ${LOCAL:0:7} → ${REMOTO:0:7}"
if ! bash "$APP_DIR/deploy/atualizar.sh"; then
  echo "Falha ao subir a nova versão; voltando para ${LOCAL:0:7}."
  git -C "$APP_DIR" reset -q --hard "$LOCAL"
  "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt" || true
  systemctl restart nfse
  exit 1
fi
