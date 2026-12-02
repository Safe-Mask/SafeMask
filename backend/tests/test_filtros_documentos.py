"""Listagem de documentos filtrada sem atravessar equipes ou empresas (#205)."""
from datetime import datetime

import pytest

from app.core.security import criar_token_jwt
from app.models.usuario_equipe import UsuarioEquipe


def _auth(usuario):
    return {"Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email})}"}


@pytest.fixture
def cenario(seed, documento):
    db = seed["db"]
    vinculo_externo = db.query(UsuarioEquipe).filter_by(user_id=seed["usuario_globex"].user_id).one()
    docs = [
        documento(seed["user_team_a"], nome_original="Contrato 100% A", criado_em=datetime(2026, 10, 12, 23, 59),
                  nivel_seguranca=3),
        documento(seed["user_team_b"], nome_original="Contrato 100x B", criado_em=datetime(2026, 10, 13),
                  status_processamento="ERRO"),
        documento(seed["user_team_a"], nome_original="Contrato arquivado", ativo=False),
        documento(vinculo_externo.user_team_id, nome_original="Contrato 100% externo", nivel_seguranca=3),
    ]
    db.add_all(docs)
    db.commit()
    return seed, docs


def _listar(client, cenario, params=None):
    seed, _ = cenario
    return client.get("/documentos/censurados", headers=_auth(seed["usuario"]), params=params)


def test_lista_sem_filtros_oculta_inativos_e_outra_empresa(client, cenario):
    _, docs = cenario
    resposta = _listar(client, cenario)
    assert resposta.status_code == 200
    assert {d["doc_id"] for d in resposta.json()["documentos"]} == {docs[0].doc_id, docs[1].doc_id}
    assert resposta.json()["total"] == 2


def test_filtros_combinados_e_busca_literal(client, cenario):
    seed, docs = cenario
    resposta = _listar(client, cenario, {"team_id": seed["equipe_a"].team_id, "busca": "CONTRATO 100%",
                                        "nivel_seguranca": 3, "status_processamento": "CONCLUIDO",
                                        "data_inicio": "2026-10-12", "data_fim": "2026-10-12"})
    assert resposta.status_code == 200
    assert resposta.json()["total"] == 1
    assert resposta.json()["documentos"][0]["doc_id"] == docs[0].doc_id
    assert resposta.json()["documentos"][0]["status_processamento"] == "CONCLUIDO"
    literal = _listar(client, cenario, {"busca": "100%"}).json()["documentos"]
    assert [d["doc_id"] for d in literal] == [docs[0].doc_id]


def test_filtro_equipe_externa_nao_revela_documentos(client, cenario):
    seed, _ = cenario
    resposta = _listar(client, cenario, {"team_id": seed["equipe_globex"].team_id})
    assert resposta.status_code == 200
    assert resposta.json()["total"] == 0


@pytest.mark.parametrize("params", [
    {"nivel_seguranca": 5},
    {"status_processamento": "INVALIDO"},
    {"data_inicio": "2026-10-13", "data_fim": "2026-10-12"},
    {"data_inicio": "invalida"},
])
def test_filtros_invalidos_recusados(client, cenario, params):
    assert _listar(client, cenario, params).status_code == 422
