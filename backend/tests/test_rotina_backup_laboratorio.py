"""O agendamento do laboratório não recebe configuração de produção."""
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

fcntl = pytest.importorskip("fcntl", reason="A rotina systemd/lock exige um ambiente POSIX.")

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "rotina_backup_laboratorio.py"


@pytest.fixture
def estado(tmp_path):
    d = tmp_path / "estado"
    d.mkdir(mode=0o700)
    return d


def autorizar(estado):
    marcador = estado / "habilitado"
    marcador.write_text("somente-laboratorio\n")
    marcador.chmod(0o600)


def rodar(operacao, estado, *args):
    r = subprocess.run(
        [sys.executable, str(SCRIPT), operacao, "--estado", str(estado), *map(str, args)],
        capture_output=True, text=True, timeout=300,
    )
    return r.returncode, json.loads(r.stdout)


def gravar(estado, resultado="sucesso", quando=None):
    p = estado / "ultima-execucao.json"
    p.write_text(json.dumps({
        "versao": 1, "resultado": resultado,
        "instante_utc": (quando or datetime.now(UTC)).isoformat(),
    }))
    p.chmod(0o600)


def test_desabilitado_por_padrao(estado):
    codigo, saida = rodar("executar", estado, "--pg-bin", estado / "inexistente")
    assert codigo == 1 and saida["motivo"] == "desabilitado"
    assert list(estado.iterdir()) == []


def test_marcador_inseguro_nao_habilita(estado):
    autorizar(estado)
    (estado / "habilitado").chmod(0o644)
    codigo, saida = rodar("executar", estado, "--pg-bin", estado / "inexistente")
    assert codigo == 1 and saida["motivo"] == "desabilitado"
    assert not (estado / "ultima-execucao.json").exists()


@pytest.mark.parametrize("caso", ["ausente", "velho", "futuro", "falha", "em_execucao", "invalido"])
def test_monitor_alerta_quando_nao_ha_sucesso_recente(estado, caso):
    autorizar(estado)
    if caso == "velho":
        gravar(estado, quando=datetime.now(UTC) - timedelta(hours=27))
    elif caso == "futuro":
        gravar(estado, quando=datetime.now(UTC) + timedelta(hours=1))
    elif caso in ("falha", "em_execucao"):
        gravar(estado, caso)
    elif caso == "invalido":
        p = estado / "ultima-execucao.json"
        p.write_text("{malformado")
        p.chmod(0o600)
    codigo, saida = rodar("monitorar", estado, "--max-horas", 26)
    assert codigo == 1 and saida["resultado"] == "falha"


@pytest.mark.parametrize("idade", ["nan", "inf", "-inf", "0"])
def test_monitor_recusa_idade_nao_finita(estado, idade):
    autorizar(estado)
    gravar(estado)
    codigo, saida = rodar("monitorar", estado, f"--max-horas={idade}")
    assert codigo == 1 and saida["resultado"] == "falha"


def test_monitor_sucesso_recente(estado):
    autorizar(estado)
    gravar(estado)
    codigo, saida = rodar("monitorar", estado, "--max-horas", 26)
    assert codigo == 0 and saida["resultado"] == "sucesso"


def test_falha_execucao_substitui_sucesso_anterior(estado):
    autorizar(estado)
    gravar(estado)
    codigo, saida = rodar("executar", estado, "--pg-bin", estado / "inexistente")
    assert codigo == 1 and saida["motivo"] == "ensaio_falhou"
    dados = json.loads((estado / "ultima-execucao.json").read_text())
    assert dados["resultado"] == "falha"
    assert rodar("monitorar", estado)[0] == 1


def test_execucao_concorrente_nao_sobrescreve_estado(estado):
    autorizar(estado)
    gravar(estado)
    anterior = (estado / "ultima-execucao.json").read_bytes()
    trava = estado / "rotina.lock"
    trava.touch(mode=0o600)
    with trava.open("r+") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        codigo, saida = rodar("executar", estado, "--pg-bin", estado / "inexistente")
        assert codigo == 1 and saida["motivo"] == "ocupado"
    assert anterior == (estado / "ultima-execucao.json").read_bytes()


@pytest.mark.skipif(os.getenv("SAFEMASK_TESTE_BACKUP_POSTGRESQL") != "1",
                    reason="Ensaio PostgreSQL obrigatório só na execução explícita")
def test_execucao_e_monitor_em_postgresql_real(estado, monkeypatch):
    autorizar(estado)
    monkeypatch.setenv("PGHOST", "nao-usar.invalid")
    monkeypatch.setenv("PGPASSWORD", "CANARIO_FICTICIO_NAO_IMPRIMIR")
    monkeypatch.setenv("DATABASE_URL", "postgresql://nao-usar.invalid/proibido")
    args = ["--pg-bin", os.environ["SAFEMASK_PG_BIN"]] if os.getenv("SAFEMASK_PG_BIN") else []
    codigo, saida = rodar("executar", estado, *args)
    assert codigo == 0 and saida["resultado"] == "sucesso"
    registro = estado / "ultima-execucao.json"
    assert registro.stat().st_mode & 0o077 == 0
    assert set(json.loads(registro.read_text())) == {"versao", "resultado", "instante_utc"}
    assert "CANARIO_FICTICIO_NAO_IMPRIMIR" not in registro.read_text()
    assert rodar("monitorar", estado, "--max-horas", 26)[0] == 0


def test_modelo_real_exige_adaptador_e_nao_confirma_pausa_automaticamente():
    modelos = SCRIPT.parents[1] / "documentation/operacao/modelos-backup"
    servico = (modelos / "safemask-backup-real.service.example").read_text()
    executar_linha, = [linha for linha in servico.splitlines() if linha.startswith("ExecStart=")]
    assert executar_linha.startswith("ExecStart=/usr/local/sbin/safemask-janela-backup -- ")
    assert "backup_coordenado.py criar" in executar_linha
    assert "--confirmar-pausa-escritas" not in servico
    assert "ExecStopPost=/usr/local/sbin/safemask-retomada-backup" in servico
    assert "ConditionPathExists=/etc/safemask/backup-producao.habilitado" in servico
    assert "OnFailure=safemask-backup-alerta@%n.service" in servico
    timer = (modelos / "safemask-backup-real.timer.example").read_text()
    # Não disparar um backup de produção fora da janela aprovada por atraso/boot.
    assert "Persistent=false" in timer


def test_modelo_laboratorial_nunca_le_configuracao_do_banco_real():
    modelos = SCRIPT.parents[1] / "documentation/operacao/modelos-backup"
    servico = (modelos / "safemask-backup-lab.service.example").read_text()
    assert "rotina_backup_laboratorio.py executar" in servico
    assert "ConditionPathExists=/var/lib/safemask-backup-lab/habilitado" in servico
    assert "EnvironmentFile=" not in servico
    assert "--confirmar-pausa-escritas" not in servico
    assert "OnFailure=safemask-backup-alerta@%n.service" in servico
