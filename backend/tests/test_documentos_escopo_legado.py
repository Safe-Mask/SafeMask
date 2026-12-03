"""Documentos e lixeira não confiam em vínculos legados entre empresas."""

import pytest

from app.core.security import criar_token_jwt
from app.models.usuario_equipe import UsuarioEquipe


@pytest.fixture
def vinculos_inconsistentes(seed, documento):
    db = seed["db"]
    # Simula registros antigos incoerentes, que as rotas atuais não criam.
    vinculo = UsuarioEquipe(
        user_id=seed["usuario_globex"].user_id,
        team_id=seed["equipe_a"].team_id,
        cargo_id=seed["cargo_membro"].cargo_id,
    )
    db.add_all([
        vinculo,
        UsuarioEquipe(
            user_id=seed["usuario"].user_id,
            team_id=seed["equipe_globex"].team_id,
            cargo_id=seed["cargo_lider"].cargo_id,
        ),
    ])
    db.flush()
    db.add_all([
        documento(seed["user_team_a"], nome_original="local.pdf"),
        documento(vinculo.user_team_id, nome_original="externo.pdf"),
    ])
    db.commit()
    usuario = seed["usuario"]
    return {"Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email, 'nome': usuario.nome})}"}


def test_documentos_e_aprovacoes_recusam_vinculo_de_autor_externo(client, seed, vinculos_inconsistentes):
    from app.models.documentos import Documento

    ids = {d.nome_original: d.doc_id for d in seed["db"].query(Documento).all()}
    local, externo = ids["local.pdf"], ids["externo.pdf"]
    h = vinculos_inconsistentes
    dados = client.get("/documentos/censurados", headers=h).json()
    assert [d["doc_id"] for d in dados["documentos"]] == [local]
    dados = client.get(f"/documentos/listar/{seed['equipe_a'].team_id}", headers=h).json()
    assert [d["doc_id"] for d in dados["documentos"]] == [local]
    for url in (
        f"/documentos/censurados/{externo}",
        f"/documentos/censurados/{externo}/arquivo",
        f"/documentos/{externo}/solicitacoes-desmascaramento",
    ):
        assert client.get(url, headers=h).status_code == 404
    assert client.post(
        f"/documentos/{externo}/solicitacoes-desmascaramento",
        headers=h, json={"versao": "original", "motivo": "auditoria"},
    ).status_code == 404


def test_lixeira_nao_lista_nem_restaura_vinculo_de_autor_externo(client, seed, vinculos_inconsistentes):
    from datetime import UTC, datetime, timedelta

    from app.models.documentos import Documento

    db = seed["db"]
    doc = db.query(Documento).filter_by(nome_original="externo.pdf").one()
    doc.ativo = False
    agora = datetime.now(UTC).replace(tzinfo=None)
    doc.excluido_em = agora - timedelta(days=1)
    doc.expurgo_em = agora + timedelta(days=10)
    db.commit()
    assert client.get("/documentos/lixeira", headers=vinculos_inconsistentes).json()["documentos"] == []
    assert client.post(
        f"/documentos/{doc.doc_id}/restaurar", headers=vinculos_inconsistentes,
    ).status_code == 404


def test_metadado_exibe_autor_real_e_nao_primeiro_membro(client, seed, documento, vinculos_inconsistentes):
    from app.models.usuario import Usuario

    db = seed["db"]
    autor = Usuario(nome="Carlos", email="carlos@safemask.example.com", senha_hash="x",
                    organizacao_id=seed["organizacao"].organizacao_id)
    db.add(autor)
    db.flush()
    vinculo = UsuarioEquipe(user_id=autor.user_id, team_id=seed["equipe_a"].team_id,
                            cargo_id=seed["cargo_membro"].cargo_id)
    db.add(vinculo)
    db.flush()
    doc = documento(vinculo.user_team_id, nome_original="carlos.pdf")
    db.add(doc)
    db.commit()
    resp = client.get(f"/documentos/censurados/{doc.doc_id}", headers=vinculos_inconsistentes)
    assert resp.status_code == 200
    assert resp.json()["autor_nome"] == "Carlos"
