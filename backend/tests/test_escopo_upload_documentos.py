"""Vínculos legados incoerentes não autorizam upload de outro tenant."""


import pytest

from app.core.security import criar_token_jwt
from app.models.documentos import Documento
from app.models.usuario_equipe import UsuarioEquipe
from tests.conftest import CONTEUDO_PDF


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


@pytest.mark.parametrize("rota", ["/documentos/upload", "/documentos/salvar-censurado"])
def test_upload_so_com_vinculo_inconsistente_recusa_sem_gravar(
    client, seed, vinculos_legados, scanner_registrado, tmp_path, rota,
):
    auth, _ = vinculos_legados
    scanner = scanner_registrado([])
    resp = client.post(
        rota, headers=auth,
        files={"file": ("contrato.pdf", CONTEUDO_PDF, "application/pdf")},
        data={"titulo": "Contrato", "nivel_seguranca": "1",
              "teams": f"[{seed['equipe_globex'].team_id}]"},
    )
    assert resp.status_code == 403
    assert seed["db"].query(Documento).count() == 0
    assert scanner.chamadas == 0
    assert not list((tmp_path / "originais").iterdir())
    assert not list((tmp_path / "censurados").iterdir())


@pytest.mark.parametrize(("rota", "status"), [("/documentos/upload", 201),
                                             ("/documentos/salvar-censurado", 403)])
def test_upload_com_equipes_mistas_nao_grava_na_organizacao_externa(
    client, seed, vinculos_legados, scanner_registrado, tmp_path, rota, status,
):
    auth, _ = vinculos_legados
    scanner_registrado([])
    resp = client.post(
        rota, headers=auth,
        files={"file": ("contrato.pdf", CONTEUDO_PDF, "application/pdf")},
        data={"titulo": "Contrato", "nivel_seguranca": "1",
              "teams": f"[{seed['equipe_a'].team_id}, {seed['equipe_globex'].team_id}]"},
    )
    assert resp.status_code == status
    docs = seed["db"].query(Documento).all()
    if status == 201:
        # Preserva contrato histórico: upload individual usa apenas o subconjunto autorizado.
        assert [d.user_team_id for d in docs] == [seed["user_team_a"]]
    else:
        assert not docs
        assert not list((tmp_path / "originais").iterdir())
        assert not list((tmp_path / "censurados").iterdir())
