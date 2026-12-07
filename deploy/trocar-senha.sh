#!/usr/bin/env bash
# Troca a senha de acesso ao sistema.  Uso: sudo bash /opt/nfse/deploy/trocar-senha.sh NOVA-SENHA [NOVO-USUARIO]
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Rode com sudo."; exit 1; }
SENHA="${1:-}"; USUARIO="${2:-}"
if [ -z "$SENHA" ] || [ "${#SENHA}" -lt 8 ] || [[ "$SENHA" == *[\'\"\\\ \$\&\|]* ]]; then
  echo "Informe uma senha com 8+ caracteres, sem aspas, barra invertida, cifrão, &, | ou espaços."; exit 1
fi
sed -i "s|^NFSE_SENHA=.*|NFSE_SENHA=$SENHA|" /etc/nfse.env
[ -n "$USUARIO" ] && sed -i "s|^NFSE_USUARIO=.*|NFSE_USUARIO=$USUARIO|" /etc/nfse.env
systemctl restart nfse
echo "✔ Senha alterada."
