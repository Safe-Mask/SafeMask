"""A listagem e as sugestões não confiam em vínculos legados entre empresas."""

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


def test_overview_preserva_cargo_local_e_isola_organizacao(client, seed, vinculos_inconsistentes):
    resp = client.get("/equipes/overview", headers=vinculos_inconsistentes)
    assert resp.status_code == 200
    dados = resp.json()
    equipes = {e["team_id"]: e for e in dados["equipes"]}
    a, b = seed["equipe_a"].team_id, seed["equipe_b"].team_id
    assert set(equipes) == {a, b}
    assert equipes[a]["cargo_usuario"] == "lider"
    assert equipes[b]["cargo_usuario"] == "membro"
    assert equipes[a]["membros"] == 1
    assert equipes[a]["documentos"] == 1
    assert [m["user_id"] for m in equipes[a]["membros_lista"]] == [seed["usuario"].user_id]
    assert dados["metrics"]["total_equipes"] == 2
    assert dados["metrics"]["total_membros"] == 1
    assert dados["metrics"]["total_documentos"] == 1


def test_detalhe_nao_lista_documento_nem_membro_de_outra_empresa(client, seed, vinculos_inconsistentes):
    resp = client.get(f"/equipes/{seed['equipe_a'].team_id}", headers=vinculos_inconsistentes)
    assert resp.status_code == 200
    dados = resp.json()
    assert dados["membros"] == 1
    assert dados["documentos"] == 1
    assert [m["user_id"] for m in dados["membros_lista"]] == [seed["usuario"].user_id]
    assert [d["nome_original"] for d in dados["documentos_lista"]] == ["local.pdf"]
    assert client.get(
        f"/equipes/{seed['equipe_globex'].team_id}", headers=vinculos_inconsistentes
    ).status_code == 404


def test_sugestoes_nao_expoem_cadastro_de_outra_empresa(client, vinculos_inconsistentes):
    resp = client.get("/equipes/form-data", headers=vinculos_inconsistentes)
    assert resp.status_code == 200
    assert resp.json()["membros_sugeridos"] == []
    assert resp.json()["usuarios_disponiveis"] == []


@pytest.mark.parametrize("metodo", ["patch", "delete"])
def test_lider_nao_pode_alterar_vinculo_externo(client, seed, vinculos_inconsistentes, metodo):
    db = seed["db"]
    team, externo = seed["equipe_a"].team_id, seed["usuario_globex"].user_id
    vinculo = db.query(UsuarioEquipe).filter_by(team_id=team, user_id=externo).one()
    cargo_anterior = vinculo.cargo_id
    url = f"/equipes/{team}/membros/{externo}"
    kwargs = {"json": {"cargo": "supervisor"}} if metodo == "patch" else {}
    resposta = getattr(client, metodo)(url, headers=vinculos_inconsistentes, **kwargs)
    inexistente = getattr(client, metodo)(
        f"/equipes/{team}/membros/999999", headers=vinculos_inconsistentes, **kwargs)
    assert resposta.status_code == inexistente.status_code == 404
    assert resposta.json() == inexistente.json()
    db.expire_all()
    assert db.get(UsuarioEquipe, vinculo.user_team_id).cargo_id == cargo_anterior


@pytest.mark.parametrize("metodo", ["patch", "delete"])
def test_lider_externo_nao_conta_para_proteger_ultimo_lider_local(client, seed, metodo):
    db = seed["db"]
    team = seed["equipe_a"].team_id
    local = seed["usuario"]
    db.add(UsuarioEquipe(user_id=seed["usuario_globex"].user_id, team_id=team,
                         cargo_id=seed["cargo_lider"].cargo_id))
    db.commit()
    auth = {"Authorization": f"Bearer {criar_token_jwt({'sub': local.email})}"}
    kwargs = {"json": {"cargo": "membro"}} if metodo == "patch" else {}
    resp = getattr(client, metodo)(f"/equipes/{team}/membros/{local.user_id}", headers=auth, **kwargs)
    assert resp.status_code == 400
    assert "sem líder" in resp.json()["detail"]
    db.expire_all()
    assert db.query(UsuarioEquipe).filter_by(team_id=team, user_id=local.user_id).one().cargo_id == seed["cargo_lider"].cargo_id
