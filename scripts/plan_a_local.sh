#!/usr/bin/env bash
# Plano A: sobe o SafeMask inteiro num host unico para a demo na rede local.
#
# - Backend e client na MESMA origem (http://IP:8000), sem tela de servidor.
# - Banco SQLite local, chave de cifra local e pasta monitorada de exemplo.
# - Cria o admin com senha conhecida e ja troca a senha inicial (sem bloqueio).
#
# Uso:
#   scripts/plan_a_local.sh            # sobe usando o estado em backend/.plan_a
#   scripts/plan_a_local.sh --reset    # apaga banco/chave/PDFs e comeca do zero
#
# Variaveis uteis:
#   PLAN_A_SENHA=...        senha final do admin (default SafeMask123!)
#   SERVICE_PORTA=8000      porta da API/client
#   PLAN_A_DIR=...          diretorio de runtime (default backend/.plan_a)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
CLIENT="$ROOT/client"
PY="$BACKEND/.venv/bin/python"
UVICORN="$BACKEND/.venv/bin/uvicorn"

PLAN_A_DIR="${PLAN_A_DIR:-$BACKEND/.plan_a}"
PASTA_DEMO="$PLAN_A_DIR/pasta"
SERVICE_PORTA="${SERVICE_PORTA:-8000}"
EMAIL="admin@safemask.example.com"
SENHA_INICIAL="${SAFEMASK_ADMIN_SENHA:-SafeMask123!}"
SENHA_FINAL="${PLAN_A_SENHA:-SafeMask123!}"
BASE="http://127.0.0.1:${SERVICE_PORTA}"

if [ "${1:-}" = "--reset" ]; then
  echo "Resetando banco, chave e PDFs de demonstracao..."
  rm -f "$PLAN_A_DIR/safemask.db" "$PLAN_A_DIR/chave.key"
  rm -f "$PASTA_DEMO"/*.pdf 2>/dev/null || true
fi

mkdir -p "$PLAN_A_DIR" "$PASTA_DEMO"
chmod 700 "$PLAN_A_DIR"

if [ ! -x "$PY" ] || [ ! -x "$UVICORN" ]; then
  echo "ERRO: venv do backend nao encontrado em $BACKEND/.venv"
  echo "Rode: cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt requirements-dev.txt"
  exit 1
fi

if [ ! -f "$CLIENT/dist/index.html" ]; then
  echo "Build do client ausente; gerando agora..."
  if [ ! -d "$CLIENT/node_modules" ]; then
    echo "ERRO: rode antes: cd client && npm ci && npm run build"
    exit 1
  fi
  ( cd "$CLIENT" && npm run build )
fi

if [ ! -f "$PLAN_A_DIR/secret.key" ]; then
  ( umask 077; "$PY" -c 'import secrets; print(secrets.token_urlsafe(48))' > "$PLAN_A_DIR/secret.key" )
fi
export SECRET_KEY="$(cat "$PLAN_A_DIR/secret.key")"
export DATABASE_URL="sqlite:///$PLAN_A_DIR/safemask.db"
export SAFEMASK_CHAVE_ARQUIVO="$PLAN_A_DIR/chave.key"
export SAFEMASK_ADMIN_SENHA="$SENHA_INICIAL"
export SERVICE_PASTA_BASE="$PASTA_DEMO"
export SERVICE_PORTA
export SERVICE_INTERVALO_WATCH="${SERVICE_INTERVALO_WATCH:-5}"
export ENVIRONMENT="${ENVIRONMENT:-development}"

if ! ls "$PASTA_DEMO"/*.pdf >/dev/null 2>&1; then
  echo "Gerando PDFs de exemplo em $PASTA_DEMO ..."
  ( cd "$BACKEND" && "$PY" ../scripts/gerar_pdf_exemplo.py --out "$PASTA_DEMO" )
fi

cd "$BACKEND"
"$UVICORN" app.main:app --host 0.0.0.0 --port "$SERVICE_PORTA" --log-level info &
PID=$!
limpar() {
  kill "$PID" 2>/dev/null || true
  wait "$PID" 2>/dev/null || true
}
trap limpar INT TERM EXIT

echo "Subindo SafeMask em $BASE ..."
pronto=0
for _ in $(seq 1 90); do
  if curl -fsS "$BASE/health" >/dev/null 2>&1; then pronto=1; break; fi
  if ! kill -0 "$PID" 2>/dev/null; then
    echo "ERRO: o servidor encerrou. Veja o log acima."
    exit 1
  fi
  sleep 1
done
if [ "$pronto" != "1" ]; then
  echo "ERRO: o servidor nao respondeu em 90s."
  exit 1
fi

json_campo() {
  "$PY" -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$1"
}

login() {
  local senha="$1" corpo resposta
  corpo=$("$PY" -c 'import json,sys; print(json.dumps({"email": sys.argv[1], "senha_hash": sys.argv[2]}))' "$EMAIL" "$senha")
  resposta=$(curl -sS -X POST "$BASE/auth/login" -H 'Content-Type: application/json' --data "$corpo" || true)
  printf '%s' "$resposta" | json_campo access_token 2>/dev/null || true
}

trocar_senha() {
  local token="$1" atual="$2" nova="$3" corpo
  corpo=$("$PY" -c 'import json,sys; print(json.dumps({"senha_atual": sys.argv[1], "nova_senha": sys.argv[2]}))' "$atual" "$nova")
  curl -sS -X POST "$BASE/auth/trocar-senha" \
    -H "Authorization: Bearer $token" \
    -H 'Content-Type: application/json' \
    --data "$corpo" >/dev/null || true
}

echo "Preparando o admin..."
TOKEN="$(login "$SENHA_INICIAL")"
if [ -n "$TOKEN" ]; then
  trocar_senha "$TOKEN" "$SENHA_INICIAL" "$SENHA_FINAL"
  TOKEN="$(login "$SENHA_FINAL")"
else
  TOKEN="$(login "$SENHA_FINAL")"
fi
if [ -z "$TOKEN" ]; then
  echo "ERRO: nao consegui autenticar o admin."
  echo "Se o banco ja existia com outra senha, rode: $0 --reset"
  echo "ou informe a senha atual com PLAN_A_SENHA=<senha-atual>."
  exit 1
fi

echo "Aguardando a ingestao dos PDFs de exemplo..."
for _ in $(seq 1 30); do
  arvore=$(curl -sS "$BASE/documentos/arvore" -H "Authorization: Bearer $TOKEN" || true)
  qtd=$(printf '%s' "$arvore" | "$PY" -c 'import json,sys; d=json.load(sys.stdin); print(len(d.get("documentos") or []) + len(d.get("pastas") or []))' 2>/dev/null || echo 0)
  if [ "${qtd:-0}" -gt 0 ]; then break; fi
  sleep 1
done

IP_LAN="$(hostname -I 2>/dev/null | awk '{print $1}')"
if [ -z "${IP_LAN:-}" ]; then
  IP_LAN="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src"){print $(i+1); exit}}')"
fi

echo
echo "============================================================"
echo " SafeMask no ar (Plano A)"
echo "============================================================"
echo " Neste notebook : $BASE"
if [ -n "${IP_LAN:-}" ]; then
  echo " Na rede local  : http://${IP_LAN}:${SERVICE_PORTA}"
else
  echo " Na rede local  : use o IP deste notebook na rede"
fi
echo " Login          : $EMAIL"
echo " Senha          : $SENHA_FINAL"
echo " Pasta demo     : $PASTA_DEMO"
echo " Banco          : $PLAN_A_DIR/safemask.db"
echo "------------------------------------------------------------"
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  echo " ufw ativo: libere a porta com:"
  echo "   sudo ufw allow ${SERVICE_PORTA}/tcp"
  echo "------------------------------------------------------------"
fi
echo " Compartilhe o Wi-Fi (hotspot) e passe a URL da rede local."
echo " Ctrl-C encerra o servidor."
echo "============================================================"
echo

wait "$PID"
