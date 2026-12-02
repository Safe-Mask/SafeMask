#!/usr/bin/env bash
# Um CI antigo pode concluir depois de um push mais novo. Só publica a revisão
# validada se ela continuar sendo o topo da main; falha na consulta não libera.
set -euo pipefail
: "${SHA_CANDIDATO:?SHA candidato ausente}"
: "${GITHUB_OUTPUT:?Saída do workflow ausente}"
[[ "$SHA_CANDIDATO" =~ ^[a-f0-9]{40}$ ]] || exit 1
resultado="$(git ls-remote --exit-code origin refs/heads/main)"
atual="${resultado%%$'\t'*}"
[[ "$atual" =~ ^[a-f0-9]{40}$ ]] || exit 1
if [[ "$atual" == "$SHA_CANDIDATO" ]]; then
  printf 'deploy=true\n' >> "$GITHUB_OUTPUT"
else
  printf 'deploy=false\n' >> "$GITHUB_OUTPUT"
  echo 'Publicação ignorada: há uma revisão mais recente na main.'
fi
