"""Navegador de pastas: estrutura do disco filtrada por autorizacao."""

import hashlib
from pathlib import Path

from app.core.security import criar_token_jwt
from app.models import Documento
from app.models.usuario_equipe import UsuarioEquipe
from app.routes import documentos as documentos_routes
from tests.conftest import CONTEUDO_PDF


def _auth(usuario):
    token = criar_token_jwt({"sub": usuario.email, "nome": usuario.nome})
    return {"Authorization": f"Bearer {token}"}


class _GerenteFalso:
    def __init__(self, base: Path):
        self.base = base

    def status(self):
        return {"pasta_base": str(self.base), "motivo": None}


def _documento(seed, team_id: int, caminho: Path, nome: str, origem: str = "pasta"):
    conteudo = CONTEUDO_PDF + nome.encode()
    caminho.write_bytes(conteudo)
    documento = Documento(
        user_team_id=team_id,
        nome_original=Path(nome).stem,
        extensao="pdf",
        tamanho_bytes=len(conteudo),
        nivel_seguranca=2,
        chave_criptografica="chave",
        hash_documento=hashlib.sha256(conteudo).hexdigest(),
        caminho_storage=str(caminho),
        status_processamento="CONCLUIDO",
        origem=origem,
        enviado_por_user_id=None,
    )
    seed["db"].add(documento)
    return documento


def test_arvore_lista_pastas_e_filtra_documentos_por_equipe(client, seed, tmp_path, monkeypatch):
    base = tmp_path / "base"
    subpasta = base / "equipe-a"
    subpasta.mkdir(parents=True)
    _documento(seed, seed["user_team_b"], base / "raiz.pdf", "raiz.pdf")
    _documento(seed, seed["user_team_a"], subpasta / "contrato.pdf", "contrato.pdf")
    _documento(seed, seed["user_team_a"], subpasta / "sigiloso.pdf", "sigiloso.pdf")

    vinculo_globex = seed["db"].query(UsuarioEquipe).filter(
        UsuarioEquipe.team_id == seed["equipe_globex"].team_id
    ).one()
    _documento(seed, vinculo_globex.user_team_id, base / "globex.pdf", "globex.pdf")
    seed["db"].commit()

    monkeypatch.setattr(
        documentos_routes.watch_manager,
        "obter_gerenciador",
        lambda: _GerenteFalso(base),
    )

    resposta = client.get("/documentos/arvore", headers=_auth(seed["usuario"]))
    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert dados["caminho_atual"] == ""
    assert dados["pai"] is None
    assert [pasta["nome"] for pasta in dados["pastas"]] == ["equipe-a"]
    assert dados["pastas"][0]["pdfs"] == 2
    assert [doc["nome"] for doc in dados["documentos"]] == ["raiz.pdf"]
    assert dados["documentos"][0]["origem"] == "pasta"
    assert dados["documentos"][0]["enviado_por_nome"] is None

    resposta = client.get(
        "/documentos/arvore",
        params={"caminho": "equipe-a"},
        headers=_auth(seed["usuario"]),
    )
    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert dados["pai"] == ""
    assert [doc["nome"] for doc in dados["documentos"]] == ["contrato.pdf", "sigiloso.pdf"]
    assert all(doc["preview_url"].startswith("/documentos/censurados/") for doc in dados["documentos"])


def test_arvore_recusa_caminho_fora_da_pasta(client, seed, tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    (tmp_path / "segredo.pdf").write_bytes(CONTEUDO_PDF)
    monkeypatch.setattr(
        documentos_routes.watch_manager,
        "obter_gerenciador",
        lambda: _GerenteFalso(base),
    )

    resposta = client.get(
        "/documentos/arvore",
        params={"caminho": "../"},
        headers=_auth(seed["usuario"]),
    )
    assert resposta.status_code == 400
    assert "fora da pasta" in resposta.json()["detail"]


def test_arvore_sem_pasta_configurada(client, seed, monkeypatch):
    class _SemPasta:
        def status(self):
            return {"pasta_base": None, "motivo": "Pasta base nao configurada."}

    monkeypatch.setattr(
        documentos_routes.watch_manager,
        "obter_gerenciador",
        lambda: _SemPasta(),
    )

    resposta = client.get("/documentos/arvore", headers=_auth(seed["usuario"]))
    assert resposta.status_code == 200, resposta.text
    dados = resposta.json()
    assert dados["pasta_base"] is None
    assert dados["pastas"] == []
    assert dados["documentos"] == []
    assert dados["motivo"] == "Pasta base nao configurada."
