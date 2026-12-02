"""Ensaio opt-in com PostgreSQL real, sem conexão com instalações externas."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(os.getenv("SAFEMASK_TESTE_EXPURGO_POSTGRESQL") != "1",
                    reason="requer PostgreSQL server/client local para cluster descartável")
def test_expurgo_agendado_em_postgresql_real():
    script = Path(__file__).resolve().parents[2] / "scripts" / "ensaio_expurgo_postgresql.py"
    comando = [sys.executable, str(script)]
    if pg_bin := os.getenv("SAFEMASK_PG_BIN"):
        comando.extend(["--pg-bin", pg_bin])
    resultado = subprocess.run(comando, capture_output=True, text=True, timeout=180)
    assert resultado.returncode == 0, resultado.stderr
    relatorio = json.loads(resultado.stdout)
    for etapa in ("configuracao_recusada", "simulacao_sem_alteracoes", "execucao_sem_guarda_recusada",
                  "trava_documento", "trava_armazenamento", "referencia_outra_organizacao",
                  "expurgo_concluido", "retry_idempotente", "auditoria_preservada"):
        assert relatorio[etapa] is True, etapa
