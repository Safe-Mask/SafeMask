"""Eventos reais da trilha, sem copiar os detalhes privados ao logger."""
import io
import json
import logging
from datetime import datetime

import pytest
from fastapi import Request
from sqlalchemy import event

from app.core import audit
from app.models.log_auditoria import LogAuditoria


@pytest.fixture
def eventos():
    saida = io.StringIO()
    logger = logging.getLogger("safemask.audit.json")
    handler = logging.StreamHandler(saida)
    logger.addHandler(handler)
    try:
        yield lambda: [json.loads(linha) for linha in saida.getvalue().splitlines()]
    finally:
        logger.removeHandler(handler)


def test_emissao_real_por_evento_confirmado(db_session, seed, eventos):
    user = seed["usuario"].user_id
    team = seed["equipe_a"].team_id
    req = Request({"type": "http", "headers": [(b"x-forwarded-for", b"segredo-ip-ficticio"),
                                                       (b"authorization", b"Bearer segredo-token-ficticio")]})
    linha = audit.registrar(db_session, req, user, audit.ACAO_VER_CENSURADO,
                           team_id=team, detalhe="segredo-conteudo-ficticio")
    evento, = eventos()
    assert evento == {
        "schema_version": 1, "data_hora": evento["data_hora"], "tipo": "auditoria",
        "nivel": "INFO", "acao": audit.ACAO_VER_CENSURADO, "resultado": "sucesso",
        "contexto": {"log_id": linha.log_id, "user_id": user, "doc_id": None,
                     "team_id": team, "cargo_id": seed["cargo_lider"].cargo_id, "alvo_user_id": None},
        "motivo": None, "duracao_ms": None,
    }
    assert datetime.fromisoformat(evento["data_hora"]).utcoffset().total_seconds() == 0
    assert db_session.get(LogAuditoria, linha.log_id).detalhe == "segredo-conteudo-ficticio"
    assert "segredo" not in json.dumps(evento)
    assert not logging.getLogger("safemask.audit.json").propagate


def test_login_real_negado_e_sucesso(client, seed, eventos):
    email = seed["usuario"].email
    assert client.post("/auth/login", json={"email": email, "senha_hash": "ErradaFicticia123!"}).status_code == 401
    assert client.post("/auth/login", json={"email": email, "senha_hash": "SenhaForte123!"}).status_code == 200
    falha, sucesso = eventos()
    assert falha["acao"] == audit.ACAO_LOGIN_FALHO
    assert (falha["nivel"], falha["resultado"], falha["motivo"]) == ("WARNING", "negado", "autenticacao_falhou")
    assert (sucesso["acao"], sucesso["resultado"]) == (audit.ACAO_LOGIN, "sucesso")
    assert email not in json.dumps(eventos())
    assert "ErradaFicticia123!" not in json.dumps(eventos())


def test_commit_externo_e_rollback_nao_emitem_sucesso_falso(db_session, seed, eventos):
    user = seed["usuario"].user_id
    audit.registrar(db_session, None, user, audit.ACAO_LOGIN, commit=False)
    assert eventos() == []
    db_session.rollback()
    db_session.commit()
    assert eventos() == []
    linha = audit.registrar(db_session, None, user, audit.ACAO_LOGIN, commit=False)
    assert eventos() == []
    db_session.commit()
    evento, = eventos()
    assert evento["contexto"]["log_id"] == linha.log_id


def test_falha_commit_emite_so_codigo_seguro(db_session, seed, eventos):
    user = seed["usuario"].user_id
    def recusar(_session):
        raise RuntimeError("credencial-ficticia-nao-logar")
    event.listen(db_session, "before_commit", recusar)
    try:
        audit.registrar(db_session, None, user, audit.ACAO_LOGIN)
    finally:
        event.remove(db_session, "before_commit", recusar)
    evento, = eventos()
    assert (evento["tipo"], evento["nivel"], evento["resultado"], evento["motivo"]) == (
        "operacional", "ERROR", "erro", "falha_registrar_auditoria")
    assert "credencial" not in json.dumps(evento)
    assert db_session.query(LogAuditoria).count() == 0


def test_acao_desconhecida_nao_vaza_entrada(db_session, seed, eventos):
    audit.registrar(db_session, None, seed["usuario"].user_id, "segredo_ficticio")
    evento, = eventos()
    assert evento["motivo"] == "falha_registrar_auditoria"
    assert "segredo" not in json.dumps(evento)
    assert db_session.query(LogAuditoria).count() == 0


def test_logger_indisponivel_preserva_trilha(db_session, seed):
    class FalhaHandler(logging.Handler):
        def emit(self, _record):
            raise RuntimeError("segredo-ficticio")
    logger = logging.getLogger("safemask.audit.json")
    handler = FalhaHandler()
    logger.addHandler(handler)
    try:
        linha = audit.registrar(db_session, None, seed["usuario"].user_id, audit.ACAO_LOGIN)
        assert db_session.get(LogAuditoria, linha.log_id) is not None
    finally:
        logger.removeHandler(handler)


def test_savepoint_so_emite_apos_commit_externo(db_session, seed, eventos):
    user = seed["usuario"].user_id
    with db_session.begin_nested():
        audit.registrar(db_session, None, user, audit.ACAO_LOGIN, commit=False)
    assert eventos() == []
    db_session.rollback()
    assert eventos() == []
    with db_session.begin_nested():
        linha = audit.registrar(db_session, None, user, audit.ACAO_LOGIN, commit=False)
    assert eventos() == []
    db_session.commit()
    evento, = eventos()
    assert evento["contexto"]["log_id"] == linha.log_id


def test_convite_e_acao_controlada_para_integracao(db_session, seed, eventos):
    linha = audit.registrar(db_session, None, seed["usuario"].user_id, "convite_empresa",
                            team_id=seed["equipe_a"].team_id)
    evento, = eventos()
    assert evento["acao"] == "convite_empresa"
    assert linha.log_id == evento["contexto"]["log_id"]
