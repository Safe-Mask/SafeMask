"""Entrega dinamica por nivel: o coracao do modo servidor do SafeMask.

O mesmo documento pedido por cargos diferentes recebe versoes diferentes, e a
versao parcial e derivada em cada pedido, sem confiar em arquivos antigos. Cada entrega fica na auditoria
com o detalhe do que foi servido.
"""

import pytest

from app.core.security import criar_token_jwt
from app.models.log_auditoria import LogAuditoria
from tests.conftest import CONTEUDO_CENSURADO, gerar_pdf_texto

PDF_PADRAO = gerar_pdf_texto(["conteudo"])


def _auth(usuario):
    token = criar_token_jwt({"sub": usuario.email, "nome": usuario.nome})
    return {"Authorization": f"Bearer {token}"}


def _parcial(client, seed, doc_id):
    return client.get(
        f"/documentos/{doc_id}/parcial",
        headers=_auth(seed["usuario"]),
    )


def _eventos(db, doc_id, acao=None):
    db.expire_all()
    consulta = db.query(LogAuditoria).filter(LogAuditoria.doc_id == doc_id)
    if acao:
        consulta = consulta.filter(LogAuditoria.acao == acao)
    return consulta.order_by(LogAuditoria.log_id).all()


def _distribuir_cargo(db, seed, cargo):
    """Ana muda de cargo na Equipe B (membro -> supervisor/lider)."""
    from app.models.usuario_equipe import UsuarioEquipe

    vinculo_b = (
        db.query(UsuarioEquipe)
        .filter_by(user_id=seed["usuario"].user_id, team_id=seed["equipe_b"].team_id)
        .first()
    )
    vinculo_b.cargo_id = cargo.cargo_id
    db.commit()


@pytest.fixture
def doc_nivel_supervisor(client, seed, scanner_registrado):
    """Documento na Equipe B (Ana e membro la) com um item que exige nivel 2."""
    scanner = scanner_registrado([(2, 0)])
    # Nivel Basico (1): o nivel do documento tambem decide a parcial (PI-III
    # #176), e a partir do 2 o membro nao recebe mais a parcial.
    upload = client.post(
        "/documentos/upload",
        data={"titulo": "ata", "nivel_seguranca": "1",
              "teams": f'[{seed["equipe_b"].team_id}]'},
        files={"file": ("ata.pdf", PDF_PADRAO, "application/pdf")},
        headers=_auth(seed["usuario"]),
    )
    assert upload.status_code in (200, 201), upload.text
    return scanner, upload.json()["doc_id"]


def test_membro_recebe_parcial_revalidada_em_cada_pedido(
    client, seed, doc_nivel_supervisor
):
    """Membro (nivel 1) pega a versao tarjada; repetir o pedido regera e revalida."""
    scanner, doc_id = doc_nivel_supervisor
    db = seed["db"]

    primeira = _parcial(client, seed, doc_id)
    assert primeira.status_code == 200, primeira.text
    assert primeira.content.startswith(b"%PDF")
    assert scanner.chamadas_parcial == 1

    segunda = _parcial(client, seed, doc_id)
    assert segunda.status_code == 200
    assert segunda.content == primeira.content
    assert scanner.chamadas_parcial == 2

    detalhes = [e.detalhe for e in _eventos(db, doc_id, acao="ver_parcial")]
    assert "parcial_nivel1" in detalhes
    assert "parcial_nivel1_cache" not in detalhes


def test_supervisor_recebe_a_censurada_fixa(client, seed, doc_nivel_supervisor):
    """Supervisor (nivel 2): nada a cobrir, recebe a versao integralmente tarjada."""
    db = seed["db"]
    scanner, doc_id = doc_nivel_supervisor

    _distribuir_cargo(db, seed, seed["cargo_supervisor"])
    resposta = _parcial(client, seed, doc_id)

    assert resposta.status_code == 200
    assert resposta.content == CONTEUDO_CENSURADO
    detalhes = [e.detalhe for e in _eventos(db, doc_id, acao="ver_parcial")]
    assert detalhes[-1] == "parcial_nivel2"


def test_lider_recebe_o_original_integral(client, seed, doc_nivel_supervisor):
    """Lider (nivel >= descensura): recebe o original, com detalhe na trilha."""
    db = seed["db"]
    _, doc_id = doc_nivel_supervisor

    _distribuir_cargo(db, seed, seed["cargo_lider"])
    resposta = _parcial(client, seed, doc_id)

    assert resposta.status_code == 200
    assert resposta.content == PDF_PADRAO
    detalhes = [e.detalhe for e in _eventos(db, doc_id, acao="ver_original")]
    assert detalhes[-1] == "original_integral"


def test_mudanca_nos_itens_reflete_na_nova_parcial(client, seed, doc_nivel_supervisor):
    """Item novo deve entrar na proxima derivacao da parcial."""
    from app.models.dado_sensivel import DadoSensivel

    db = seed["db"]
    scanner, doc_id = doc_nivel_supervisor

    assert _parcial(client, seed, doc_id).status_code == 200
    assert scanner.chamadas_parcial == 1

    db.add(
        DadoSensivel(
            doc_id=doc_id,
            tipo_entidade="CPF",
            conteudo_hash="novo-item",
            pagina=0,
            coordenadas=[50, 50, 120, 70],
            espaco_coordenadas="pdf",
            nivel_requerido=3,
        )
    )
    db.commit()

    resposta = _parcial(client, seed, doc_id)
    assert resposta.status_code == 200
    # Item a mais -> derivacao nova; as caixas anteriores nao sao reutilizadas.
    assert scanner.chamadas_parcial == 2
    assert sum(len(v) for v in scanner.itens_para_cobrir.values()) == 2



def test_parcial_ignora_cache_legado_e_preserva_arquivo(client, seed, doc_nivel_supervisor, tmp_path):
    from app.models.dado_sensivel import DadoSensivel
    from app.models.documentos import Documento
    from app.routes.documentos import chave_dos_itens

    scanner, doc_id = doc_nivel_supervisor
    doc = seed["db"].get(Documento, doc_id)
    item = seed["db"].query(DadoSensivel).filter_by(doc_id=doc_id).one()
    caixas = {item.pagina: [(item.coordenadas, item.espaco_coordenadas)]}
    cache = tmp_path / "censurados" / f"{doc.hash_documento}_parcial_nivel1_{chave_dos_itens(caixas)}.pdf"
    cache.write_bytes(PDF_PADRAO)  # arquivo legado inseguro, nunca ler como parcial
    resp = _parcial(client, seed, doc_id)
    assert resp.status_code == 200
    assert resp.content != PDF_PADRAO
    assert scanner.chamadas_parcial == 1
    assert cache.read_bytes() == PDF_PADRAO


def test_parcial_invalida_recusada_mas_censurado_legado_preservado(
    client, seed, doc_nivel_supervisor, monkeypatch
):
    from scanner.scanner import NenhumaMascaraAplicavel

    scanner, doc_id = doc_nivel_supervisor

    def falha(*a, **kw):
        raise NenhumaMascaraAplicavel("mapping failed")

    monkeypatch.setattr(scanner, "gerar_pdf_parcial", falha)
    resp = _parcial(client, seed, doc_id)
    assert resp.status_code == 409
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.content != CONTEUDO_CENSURADO
    censurado = client.get(f"/documentos/censurados/{doc_id}/arquivo", headers=_auth(seed["usuario"]))
    assert censurado.status_code == 200
    assert censurado.content == CONTEUDO_CENSURADO
