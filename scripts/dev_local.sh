#!/usr/bin/env bash
# Sobe o servico local e o client Tauri com uma pasta de teste monitorada.
# Uso: scripts/dev_local.sh
set -euo pipefail

raiz="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
porta="${SERVICE_PORTA:-8000}"
pasta="${SAFEMASK_PASTA_BASE:-$raiz/.dados/inbox}"
senha="${SAFEMASK_ADMIN_SENHA:-SafeMask123!}"

mkdir -p "$pasta"

equipe_padrao="${SERVICE_EQUIPE_PADRAO:-Documentos da empresa}"

# Nao exportar SERVICE_PASTA_BASE: assim a pasta escolhida no app fica
# persistida no service.yaml e nao e sobreposta pelo ambiente no proximo boot.
yaml="$raiz/backend/service.yaml"
if [ ! -f "$yaml" ]; then
  printf 'pasta_base: "%s"\nporta: %s\nequipe_padrao: "%s"\nintervalo_watch: 10\n' \
    "$pasta" "$porta" "$equipe_padrao" > "$yaml"
fi

export SERVICE_PORTA="$porta"
export SERVICE_EQUIPE_PADRAO="$equipe_padrao"
export SAFEMASK_ADMIN_SENHA="$senha"

if [ -x "$raiz/backend/.venv/bin/python" ]; then
  python_bin="$raiz/backend/.venv/bin/python"
elif [ -x "$raiz/venv/bin/python" ]; then
  python_bin="$raiz/venv/bin/python"
else
  echo "Python do backend nao encontrado. Crie com: python -m venv backend/.venv" >&2
  exit 1
fi

(
  cd "$raiz/backend"
  exec "$python_bin" -m uvicorn app.main:app --reload --host 127.0.0.1 --port "$porta"
) &
backend_pid=$!

limpar() {
  kill "$backend_pid" 2>/dev/null || true
}
trap limpar EXIT INT TERM

echo "SafeMask dev local"
echo "  API:              http://127.0.0.1:$porta"
echo "  Pasta monitorada: $pasta"
echo "  Admin:            admin@safemask.example.com"
echo "  Senha inicial:    $senha (somente em banco novo; troca obrigatoria no 1o acesso)"
echo "  Coloque PDFs em:  $pasta"
echo

cd "$raiz/client"
npm run tauri dev
