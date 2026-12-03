"""Vínculos legados incoerentes não autorizam escrita nem relatórios de outro tenant."""

import csv
import io
from datetime import datetime

import pdfplumber
import pytest

from app.core.security import criar_token_jwt
from app.models.documentos import Documento
from app.models.usuario_equipe import UsuarioEquipe


@pytest.fixture
def vinculos_legados(seed):
    db = seed["db"]
    autor_externo = UsuarioEquipe(
        user_id=seed["usuario_globex"].user_id,
        team_id=seed["equipe_a"].team_id,
        cargo_id=seed["cargo_membro"].cargo_id,
    )
    db.add_all([
        autor_externo,
        UsuarioEquipe(
            user_id=seed["usuario"].user_id,
            team_id=seed["equipe_globex"].team_id,
            cargo_id=seed["cargo_lider"].cargo_id,
        ),
    ])
    db.commit()
    auth = {"Authorization": f"Bearer {criar_token_jwt({'sub': seed['usuario'].email})}"}
    return auth, autor_externo.user_team_id


def test_dashboard_relatorios_excluem_autor_de_outra_organizacao(
    client, seed, vinculos_legados, documento, dados_sensiveis,
):
    auth, externo = vinculos_legados
    db = seed["db"]
    local = documento(seed["user_team_a"], nome_original="local.pdf", criado_em=datetime(2025, 2, 1))
    estrangeiro = documento(externo, nome_original="externo.pdf", criado_em=datetime(2025, 2, 2),
                            nivel_seguranca=4)
    db.add_all([local, estrangeiro])
    db.flush()
    db.add_all([dados_sensiveis(local.doc_id, nivel_requerido=1),
                dados_sensiveis(estrangeiro.doc_id, nivel_requerido=3)])
    db.commit()
    params = {"data_inicio": "2025-02-01", "data_fim": "2025-02-28", "team_id": seed["equipe_a"].team_id}

    resp = client.get("/dashboard/overview", headers=auth, params=params)
    assert resp.status_code == 200
    dados = resp.json()
    assert dados["metrics"]["total_documentos"] == 1
    assert dados["metrics"]["documentos_nivel_alto"] == 0
    assert dados["equipes"][0]["documentos"] == 1
    assert [d["nome_original"] for d in dados["documentos_recentes"]] == ["local.pdf"]
    assert dados["documentos_prioritarios"] == []

    resp = client.get("/dashboard/conformidade", headers=auth, params=params)
    assert resp.status_code == 200
    dados = resp.json()
    assert dados["por_mes"] == [{"mes": "2025-02", "documentos": 1, "tarjas": 1}]
    assert dados["tarjas_por_tipo"][0]["quantidade"] == 1

    resp = client.get("/dashboard/relatorios/csv", headers=auth, params=params)
    assert resp.status_code == 200
    linhas = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")), delimiter=";"))
    assert [(linha["Documentos"], linha["Tarjas"]) for linha in linhas] == [("1", "1")]

    resp = client.get("/dashboard/relatorios/pdf", headers=auth, params=params)
    assert resp.status_code == 200
    with pdfplumber.open(io.BytesIO(resp.content)) as pdf:
        texto = "\n".join(p.extract_text() for p in pdf.pages)
    assert "Documentos: 1" in texto and "Tarjas: 1" in texto
    assert "externo.pdf" not in texto


def test_auditoria_e_indicadores_excluem_contextos_de_outra_organizacao(
    client, seed, vinculos_legados, documento,
):
    from app.models.log_auditoria import LogAuditoria

    auth, externo = vinculos_legados
    db = seed["db"]
    autor = seed["usuario"].user_id
    autor_externo = seed["usuario_globex"].user_id
    team = seed["equipe_a"].team_id
    local = documento(seed["user_team_a"], nome_original="local.pdf")
    estrangeiro = documento(externo, nome_original="SEGREDO-EXTERNO.pdf")
    outra_equipe = documento(seed["user_team_b"], nome_original="OUTRA-EQUIPE.pdf")
    db.add_all([local, estrangeiro, outra_equipe])
    db.flush()

    def evento(user, *, doc=None, alvo=None, detalhe=None):
        return LogAuditoria(user_id=user, team_id=team, acao="ver_original",
                            resultado="negado", ip_origem="127.0.0.1",
                            data_hora=datetime(2025, 2, 2), doc_id=doc,
                            alvo_user_id=alvo, detalhe=detalhe)

    # Eventos históricos sem documento (ex. SET NULL após exclusão) continuam
    # visíveis; atores e alvos externos ou documento de outra equipe não.
    validos = [evento(autor, doc=local.doc_id), evento(autor)]
    invalidos = [
        evento(autor_externo, detalhe="externo_autor"),
        evento(autor, alvo=autor_externo, detalhe="externo_alvo"),
        evento(autor, doc=estrangeiro.doc_id, detalhe="externo_documento"),
        evento(autor, doc=outra_equipe.doc_id, detalhe="outra_equipe"),
    ]
    db.add_all(validos + invalidos)
    db.commit()
    ids_validos = {log.log_id for log in validos}
    dados = client.get("/auditoria", headers=auth, params={"team_id": team}).json()
    assert dados["total"] == 2
    assert {e["log_id"] for e in dados["eventos"]} == ids_validos
    resp = client.get("/auditoria/exportar", headers=auth, params={"team_id": team})
    assert resp.status_code == 200
    linhas = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")), delimiter=";"))
    assert {int(linha["ID do evento"]) for linha in linhas} == ids_validos
    assert not any(s in resp.text for s in ("SEGREDO-EXTERNO", "OUTRA-EQUIPE", "externo_"))

    parametros = {"team_id": team, "data_inicio": "2025-02-01", "data_fim": "2025-02-28"}
    resumo = client.get("/dashboard/conformidade", headers=auth, params=parametros)
    assert resumo.status_code == 200
    assert resumo.json()["negados"] == {
        "visivel": True, "dias": 28, "total": 2,
        "por_acao": [{"acao": "ver_original", "quantidade": 2}],
    }
    assert db.query(LogAuditoria).count() == 6
