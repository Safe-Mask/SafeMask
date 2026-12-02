"""Ensaio isolado e opcional de replicação e promoção do banco."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ensaio_failover_postgresql.py"


def test_ensaio_failover_sem_binarios_falha_sem_expor_segredos(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://nao-usar.invalid/proibido")
    monkeypatch.setenv("PGPASSWORD", "CANARIO_FICTICIO_NAO_IMPRIMIR")
    r = subprocess.run([sys.executable, str(SCRIPT), "--pg-bin", str(tmp_path)],
                       capture_output=True, text=True, timeout=15)
    assert r.returncode == 1
    assert json.loads(r.stdout) == {"evento": "ensaio_failover", "resultado": "falha", "fase": "preparar"}
    assert not r.stderr
    assert "CANARIO_FICTICIO_NAO_IMPRIMIR" not in r.stdout


@pytest.mark.skipif(os.getenv("SAFEMASK_TESTE_FAILOVER_POSTGRESQL") != "1",
                    reason="Ensaio de failover isolado, ativado explicitamente")
def test_ensaio_failover_postgresql_real(monkeypatch):
    monkeypatch.setenv("PGHOST", "nao-usar.invalid")
    monkeypatch.setenv("DATABASE_URL", "postgresql://nao-usar.invalid/proibido")
    monkeypatch.setenv("PGPASSWORD", "CANARIO_FICTICIO_NAO_IMPRIMIR")
    comando = [sys.executable, str(SCRIPT)]
    if os.getenv("SAFEMASK_PG_BIN"):
        comando.extend(["--pg-bin", os.environ["SAFEMASK_PG_BIN"]])
    r = subprocess.run(comando, capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout
    resultado = json.loads(r.stdout)
    assert resultado["evento"] == "ensaio_failover"
    assert resultado["resultado"] == "sucesso"
    assert resultado["replicacao_streaming"] is True
    assert resultado["tabelas"] >= 10
    assert resultado["linhas"] > 0
    assert resultado["documentos"] == 1
    assert resultado["arquivos"] == 2
    assert resultado["auditoria_replica"] > resultado["auditoria_inicial"]
    assert resultado["auditoria_promovido"] > resultado["auditoria_replica"]
    assert resultado["promocao_controlada"] is True
    assert resultado["api_reconfigurada_validada"] is True
    assert resultado["virada_banco_segundos"] >= 0
    assert resultado["validacao_api_segundos"] >= resultado["virada_banco_segundos"]
    assert resultado["perda_comparada"] == 0
    assert resultado["limpeza_confirmada"] is True
    assert not r.stderr
    assert "CANARIO_FICTICIO_NAO_IMPRIMIR" not in r.stdout
