"""Relatórios analíticos, visibilidade e filtros por equipe/período."""

import csv
import io
from datetime import datetime

import pdfplumber
import pytest

from app.core.security import criar_token_jwt
from app.models.equipe import Equipe
from app.models.log_auditoria import LogAuditoria
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe


def _auth(usuario):
    return {"Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email})}"}


@pytest.fixture
def dados(seed, documento, dados_sensiveis):
    db = seed["db"]
    a = seed["equipe_a"]
    a.nome = "=1+1"
    outro = Usuario(nome="Outra pessoa", email="outra@exemplo.com", senha_hash="x",
                    organizacao_id=seed["organizacao"].organizacao_id)
    privada = Equipe(nome="Privada", organizacao_id=outro.organizacao_id)
    db.add_all([outro, privada])
    db.flush()
    vinculo = UsuarioEquipe(user_id=outro.user_id, team_id=a.team_id, cargo_id=seed["cargo_membro"].cargo_id)
    vinculo_privado = UsuarioEquipe(user_id=outro.user_id, team_id=privada.team_id, cargo_id=seed["cargo_lider"].cargo_id)
    db.add_all([vinculo, vinculo_privado])
    db.flush()
    globex = db.query(UsuarioEquipe).filter_by(user_id=seed["usuario_globex"].user_id).one()
    fontes = [
        (vinculo.user_team_id, datetime(2025, 2, 1), "CONCLUIDO", 4, 2, True),
        (seed["user_team_a"], datetime(2025, 2, 28, 23, 59, 59, 999999), "PROCESSANDO", 3, 0, True),
        (seed["user_team_a"], datetime(2025, 1, 31, 23, 59, 59), "CONCLUIDO", 4, 5, True),
        (seed["user_team_b"], datetime(2025, 3, 1), "CONCLUIDO", 1, 3, True),
        (vinculo_privado.user_team_id, datetime(2025, 2, 1), "CONCLUIDO", 4, 8, True),
        (globex.user_team_id, datetime(2025, 2, 1), "CONCLUIDO", 4, 9, True),
        (seed["user_team_a"], datetime(2025, 2, 16), "CONCLUIDO", 4, 20, False),
    ]
    for n, (vinc, data, status, nivel, tarjas, ativo) in enumerate(fontes):
        doc = documento(vinc, criado_em=data, status_processamento=status, nivel_seguranca=nivel,
                        ativo=ativo, nome_original="TITULO-PRIVADO", hash_documento=f"{n:064d}")
        db.add(doc)
        db.flush()
        for _ in range(tarjas):
            db.add(dados_sensiveis(doc.doc_id, nivel_requerido=3))
    for equipe in [a, seed["equipe_b"], privada, seed["equipe_globex"]]:
        db.add(LogAuditoria(user_id=seed["usuario"].user_id, team_id=equipe.team_id, acao="ver_original",
                            resultado="negado", ip_origem="-", data_hora=datetime(2025, 2, 15)))
    db.commit()
    return {**seed, "privada": privada}


def _periodo(fim="2025-03-31", inicio="2025-02-01", **params):
    return {"data_inicio": inicio, "data_fim": fim, **params}


def test_overview_filtra_equipe_periodo_inclusivo_e_documentos_ativos(client, dados):
    resp = client.get("/dashboard/overview", headers=_auth(dados["usuario"]),
                      params=_periodo(fim="2025-02-28", team_id=dados["equipe_a"].team_id))
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["metrics"]["total_documentos"] == 2
    assert corpo["metrics"]["documentos_censurados"] == 1
    assert corpo["metrics"]["documentos_nivel_alto"] == 1
    assert corpo["equipes"] == [{"team_id": dados["equipe_a"].team_id, "nome": "=1+1", "documentos": 2}]
    assert len(corpo["documentos_recentes"]) == 2
    assert {d["status_processamento"] for d in corpo["documentos_recentes"]} == {"CONCLUIDO", "PROCESSANDO"}
    assert [d["nivel_seguranca"] for d in corpo["documentos_prioritarios"]] == [4, 3]


def test_conformidade_evolucao_mensal_por_equipe_com_zeros(client, dados):
    resp = client.get("/dashboard/conformidade", headers=_auth(dados["usuario"]), params=_periodo())
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["por_mes"] == [{"mes": "2025-02", "documentos": 2, "tarjas": 2},
                               {"mes": "2025-03", "documentos": 1, "tarjas": 3}]
    equipes = {e["team_id"]: e["por_mes"] for e in corpo["por_equipe"]}
    assert equipes[dados["equipe_a"].team_id] == [
        {"mes": "2025-02", "documentos": 2, "tarjas": 2, "censurados": 1, "nivel_alto": 1},
        {"mes": "2025-03", "documentos": 0, "tarjas": 0, "censurados": 0, "nivel_alto": 0}]
    assert equipes[dados["equipe_b"].team_id][1]["tarjas"] == 3
    assert len(equipes) == 2 and corpo["tarjas_por_tipo"][0]["quantidade"] == 5
    assert corpo["negados"]["total"] == 1
    resp = client.get("/dashboard/conformidade", headers=_auth(dados["usuario"]),
                      params=_periodo(team_id=dados["equipe_b"].team_id))
    assert resp.json()["negados"]["visivel"] is False
    assert len(resp.json()["por_equipe"]) == 1


ROTAS = ["/dashboard/overview", "/dashboard/conformidade", "/dashboard/relatorios/csv", "/dashboard/relatorios/pdf"]


@pytest.mark.parametrize("route", ROTAS)
def test_equipe_nao_autorizada_nao_revela_sua_existencia(client, dados, route):
    respostas = [client.get(route, headers=_auth(dados["usuario"]), params=_periodo(team_id=tid))
                 for tid in [dados["privada"].team_id, dados["equipe_globex"].team_id, 9999]]
    assert {res.status_code for res in respostas} == {403}
    assert len({res.text for res in respostas}) == 1


@pytest.mark.parametrize("route", ROTAS)
def test_periodo_invertido_e_requisicao_anonima(client, dados, route):
    assert client.get(route, headers=_auth(dados["usuario"]),
                      params=_periodo(fim="2025-02-01", inicio="2025-03-01")).status_code == 400
    assert client.get(route).status_code == 401


@pytest.mark.parametrize("nome", ["=1+1", " =1+1", "\t=1+1", "+1+1", "-1+1", "@SUM(1)", "\n=1+1"])
def test_csv_periodo_equipe_e_neutralizacao_de_formula(client, dados, nome):
    dados["equipe_a"].nome = nome
    dados["db"].commit()
    resp = client.get("/dashboard/relatorios/csv", headers=_auth(dados["usuario"]),
                      params=_periodo(fim="2025-02-28", team_id=dados["equipe_a"].team_id))
    assert resp.status_code == 200 and "text/csv" in resp.headers["content-type"]
    assert "attachment;" in resp.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")), delimiter=";"))
    assert len(rows) == 1 and rows[0]["Equipe"].startswith("'")
    assert rows[0]["Documentos"] == "2" and rows[0]["Tarjas"] == "2"
    assert rows[0]["Início (UTC)"] == "2025-02-01" and rows[0]["Fim (UTC)"] == "2025-02-28"
    assert "TITULO-PRIVADO" not in resp.text


def test_pdf_resumo_executivo_sem_titulos_de_documentos(client, dados):
    resp = client.get("/dashboard/relatorios/pdf", headers=_auth(dados["usuario"]),
                      params=_periodo(fim="2025-02-28", team_id=dados["equipe_a"].team_id))
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/pdf"
    assert "attachment;" in resp.headers["content-disposition"]
    with pdfplumber.open(io.BytesIO(resp.content)) as pdf:
        texto = "\n".join(p.extract_text() for p in pdf.pages)
    assert "Resumo executivo" in texto and "2025-02-01 a 2025-02-28" in texto
    assert "Documentos: 2" in texto and "Censurados: 1" in texto and "Tarjas: 2" in texto
    assert "TITULO-PRIVADO" not in texto and "Globex" not in texto and "Privada" not in texto
