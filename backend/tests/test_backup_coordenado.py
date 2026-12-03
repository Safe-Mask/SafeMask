"""Fluxo da ferramenta de backup; dump externo substituído por executável de teste."""
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backup_coordenado.py"


@pytest.fixture
def cenario(tmp_path, monkeypatch):
    origem = tmp_path / "uploads"
    origem.mkdir()
    (origem / "ficticio.pdf").write_bytes(b"PDF FICTICIO")
    dest = tmp_path / "backups"
    binario = tmp_path / "pg_dump"
    binario.write_text("#!/bin/sh\nfor arg in \"$@\"; do\n case \"$arg\" in --no-password) no_password=1;; --file=*) out=${arg#--file=};; esac\ndone\n[ \"$no_password\" = 1 ] || exit 2\n[ \"$FALHAR_DUMP\" = 1 ] && exit 1\nprintf 'DUMP FICTICIO' > \"$out\"\n")
    binario.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    for chave, valor in {"PGDATABASE": "lab", "PGHOST": "localhost", "PGUSER": "lab"}.items():
        monkeypatch.setenv(chave, valor)
    return origem, dest


def _rodar(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def _backup(cenario, *extra):
    origem, dest = cenario
    return _rodar("criar", "--uploads", origem, "--destino", dest, *extra)


def test_sem_confirmacao_nao_gera_backup(cenario):
    assert _backup(cenario).returncode != 0
    assert not cenario[1].exists()


def test_backup_coordenado_e_verificacao(cenario):
    r = _backup(cenario, "--confirmar-pausa-escritas")
    assert r.returncode == 0, r.stderr
    backup, = cenario[1].iterdir()
    assert backup.is_dir() and backup.stat().st_mode & 0o077 == 0
    assert (backup / "banco.dump").read_bytes() == b"DUMP FICTICIO"
    with tarfile.open(backup / "uploads.tar.gz") as arquivo:
        assert arquivo.extractfile("uploads/ficticio.pdf").read() == b"PDF FICTICIO"
    manifesto = json.loads((backup / "manifesto.json").read_text())
    assert set(manifesto["arquivos"]) == {"banco.dump", "uploads.tar.gz"}
    assert _rodar("monitorar", "--destino", cenario[1]).returncode == 0
    (backup / "banco.dump").write_bytes(b"adulterado")
    assert _rodar("monitorar", "--destino", cenario[1]).returncode != 0


@pytest.mark.parametrize("problema", ["dump", "symlink", "hardlink"])
def test_falha_nao_publica_backup(cenario, monkeypatch, problema):
    origem, dest = cenario
    if problema == "dump":
        monkeypatch.setenv("FALHAR_DUMP", "1")
    elif problema == "symlink":
        (origem / "link").symlink_to(Path(__file__))
    else:
        os.link(origem / "ficticio.pdf", origem / "link")
    assert _backup(cenario, "--confirmar-pausa-escritas").returncode != 0
    assert not dest.exists() or not list(dest.iterdir())


@pytest.mark.parametrize("horas", ["nan", "inf", "-inf", "0"])
def test_monitor_rejeita_idade_nao_finita_ou_nao_positiva(cenario, horas):
    assert _backup(cenario, "--confirmar-pausa-escritas").returncode == 0
    resultado = _rodar("monitorar", "--destino", cenario[1], f"--max-horas={horas}")
    assert resultado.returncode == 1
    assert json.loads(resultado.stdout)["resultado"] == "falha"


def test_monitor_rejeita_manifesto_com_versao_booleana(cenario):
    assert _backup(cenario, "--confirmar-pausa-escritas").returncode == 0
    backup, = cenario[1].iterdir()
    p = backup / "manifesto.json"
    manifesto = json.loads(p.read_text())
    manifesto["versao"] = True
    p.write_text(json.dumps(manifesto))
    assert _rodar("monitorar", "--destino", cenario[1]).returncode == 1


@pytest.mark.skipif(os.getenv("SAFEMASK_TESTE_BACKUP_POSTGRESQL") != "1",
                    reason="Ensaio PostgreSQL isolado, ativado explicitamente")
def test_ensaio_postgresql_real(monkeypatch):
    """Cluster novo, nunca a conexão externa herdada do ambiente."""
    monkeypatch.setenv("PGHOST", "nao-usar.invalid")
    monkeypatch.setenv("DATABASE_URL", "postgresql://nao-usar.invalid/proibido")
    monkeypatch.setenv("PGPASSWORD", "CANARIO_FICTICIO_NAO_IMPRIMIR")
    comando = [sys.executable, str(SCRIPT.with_name("ensaio_backup_postgresql.py"))]
    if os.getenv("SAFEMASK_PG_BIN"):
        comando.extend(["--pg-bin", os.environ["SAFEMASK_PG_BIN"]])
    r = subprocess.run(comando, capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout
    resultado = json.loads(r.stdout)
    assert resultado["resultado"] == "sucesso"
    assert resultado["tabelas"] >= 10
    assert resultado["documentos"] == 1
    assert resultado["arquivos"] == 2
    assert resultado["login_restaurado"] is True
    assert resultado["isolamento_verificado"] is True
    assert resultado["falhas_verificadas"] is True
    assert resultado["migracoes_integridade_aprovacao_restauradas"] is True
    assert resultado["hashes_confiaveis_restaurados"] is True
    assert resultado["adulteracao_restaurada_recusada"] is True
    assert resultado["solicitacoes_restauradas"] == 2
    assert resultado["decisao_recusada_restaurada"] is True
    assert resultado["aprovacao_restaurada"] is True
    assert resultado["revogacao_verificada"] is True
    assert not r.stderr
    assert "CANARIO_FICTICIO_NAO_IMPRIMIR" not in r.stdout + r.stderr
