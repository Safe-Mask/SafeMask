"""Executor de migrations versionado, retomável e sem repetir etapas (#212)."""
from concurrent.futures import ThreadPoolExecutor
from time import sleep

import pytest
from sqlalchemy import create_engine, inspect, text

from app import database


@pytest.fixture
def banco(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'versionado.db'}")
    yield engine
    engine.dispose()


def _versoes(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT versao FROM schema_migrations ORDER BY versao")).scalars().all()


def test_registra_migracao_e_nao_repete(banco):
    from app.migrations import aplicar

    chamadas = []
    aplicar(banco, [("001_teste", lambda: chamadas.append(1)), ("002_teste", lambda: chamadas.append(2))])
    aplicar(banco, [("001_teste", lambda: chamadas.append(3)), ("002_teste", lambda: chamadas.append(4))])
    assert chamadas == [1, 2]
    assert _versoes(banco) == ["001_teste", "002_teste"]


def test_falha_nao_marca_versao_e_retomada_nao_repete_anterior(banco):
    from app.migrations import aplicar

    def falhar():
        raise RuntimeError("falha simulada")

    chamadas = []
    with pytest.raises(RuntimeError):
        aplicar(banco, [("001_ok", lambda: chamadas.append("primeira")), ("002_falha", falhar)])
    assert _versoes(banco) == ["001_ok"]
    aplicar(banco, [("001_ok", lambda: chamadas.append("repetida")), ("002_falha", lambda: chamadas.append("segunda"))])
    assert chamadas == ["primeira", "segunda"]
    assert _versoes(banco) == ["001_ok", "002_falha"]


@pytest.mark.parametrize("versoes", [["001_x", "001_x"], ["002_x", "001_x"], ["ruim"]])
def test_rejeita_lista_invalida_antes_de_executar(banco, versoes):
    from app.migrations import aplicar

    with pytest.raises(ValueError):
        aplicar(banco, [(v, lambda: pytest.fail("migração inválida executada")) for v in versoes])
    assert "schema_migrations" not in inspect(banco).get_table_names()


def test_duas_inicializacoes_nao_repetem_etapa(banco):
    from app.migrations import aplicar

    chamadas = []

    def migracao():
        chamadas.append(1)
        sleep(0.1)

    with ThreadPoolExecutor(max_workers=2) as executor:
        resultados = [executor.submit(aplicar, banco, [("001_teste", migracao)]) for _ in range(2)]
        for resultado in resultados:
            resultado.result(timeout=10)
    assert chamadas == [1]
    assert _versoes(banco) == ["001_teste"]


def test_boot_da_api_registra_versoes():
    assert _versoes(database.engine) == [
        "001_equipes", "002_documentos", "003_extensao", "004_organizacoes", "005_auditoria", "006_indices",
        "007_fila", "008_retencao_documentos", "009_aprovacoes_desmascaramento", "010_integridade_artefatos"
    ]


def test_lifespan_preserva_fila_e_agendamento_de_auditoria(monkeypatch):
    from fastapi.testclient import TestClient

    from app.core import fila, retencao_auditoria
    from app.main import app
    from app.routes import documentos

    chamadas = []
    monkeypatch.setattr(documentos, "recuperar_fila", lambda: chamadas.append("fila"))
    monkeypatch.setattr(retencao_auditoria, "iniciar_agendamento", lambda: chamadas.append("auditoria"))
    monkeypatch.setattr(retencao_auditoria, "parar_agendamento", lambda: chamadas.append("parar auditoria"))
    monkeypatch.setattr(fila, "desligar", lambda: chamadas.append("parar fila"))
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert chamadas == ["fila", "auditoria"]
    assert chamadas == ["fila", "auditoria", "parar auditoria", "parar fila"]


def test_migracao_010_preserva_referencia_historica_sem_backfill(banco):
    with banco.begin() as conn:
        conn.execute(text("CREATE TABLE documentos (doc_id INTEGER PRIMARY KEY, hash_documento VARCHAR(255), caminho_storage VARCHAR(500))"))
        conn.execute(text("INSERT INTO documentos VALUES (1, 'hash-historico', 'legado.pdf')"))
    database.garantir_schema_integridade(banco)
    database.garantir_schema_integridade(banco)
    with banco.connect() as conn:
        assert conn.execute(text("SELECT hash_documento, caminho_storage, hash_censurado FROM documentos")).one() == (
            "hash-historico", "legado.pdf", None)
