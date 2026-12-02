"""Lixeira recuperável com PDFs fictícios; nenhum expurgo automático."""
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from app.core import fila
from app.core.security import criar_token_jwt
from app.models.documentos import Documento
from app.models.log_auditoria import LogAuditoria
from app.models.usuario_equipe import UsuarioEquipe
from tests.conftest import CONTEUDO_CENSURADO, CONTEUDO_PDF

VAR = "SAFEMASK_RETENCAO_DOCUMENTOS_DIAS"


def _auth(usuario):
    return {"Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email})}"}


def _upload(client, seed, scanner_registrado, compartilhar=False):
    scanner_registrado([(3, 0)])
    times = [seed["equipe_a"].team_id]
    if compartilhar:
        times.append(seed["equipe_b"].team_id)
    r = client.post("/documentos/upload", headers=_auth(seed["usuario"]),
        files={"file": ("contrato.pdf", CONTEUDO_PDF, "application/pdf")},
        data={"titulo": "Contrato fictício", "nivel_seguranca": "1", "teams": str(times)})
    assert r.status_code == 201, r.text
    return seed["db"].get(Documento, r.json()["doc_id"])


def _deletar(client, seed, doc):
    return client.delete(f"/documentos/{doc.doc_id}", headers=_auth(seed["usuario"]))


def _expirar(seed, doc):
    doc.excluido_em = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=10)
    doc.expurgo_em = doc.excluido_em + timedelta(days=1)
    seed["db"].commit()


def _arquivos(tmp_path):
    return sorted(p.name for pasta in ("originais", "censurados") for p in (tmp_path / pasta).glob("*.pdf"))


def test_lixeira_oculta_todas_as_rotas_sem_remover_bytes(client, seed, scanner_registrado, monkeypatch, tmp_path):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    doc_id = doc.doc_id
    antes = _arquivos(tmp_path)
    r = _deletar(client, seed, doc)
    assert r.status_code == 200 and r.json()["modo"] == "lixeira"
    assert r.json()["arquivos_apagados"] == 0
    seed["db"].expire_all()
    doc = seed["db"].get(Documento, doc_id)
    assert doc is not None and not doc.ativo
    assert doc.expurgo_em == doc.excluido_em + timedelta(days=7)
    assert _arquivos(tmp_path) == antes
    headers = _auth(seed["usuario"])
    assert client.get("/documentos/censurados", headers=headers).json()["total"] == 0
    assert client.get("/dashboard/overview", headers=headers).json()["metrics"]["total_documentos"] == 0
    assert client.get(f"/documentos/listar/{seed['equipe_a'].team_id}", headers=headers).json()["total"] == 0
    for rota in (f"/documentos/censurados/{doc_id}", f"/documentos/censurados/{doc_id}/arquivo",
                 f"/documentos/{doc_id}/original", f"/documentos/{doc_id}/parcial", f"/documentos/{doc_id}/comprovante"):
        assert client.get(rota, headers=headers).status_code == 404
    assert client.get("/documentos/fila/status", params={"doc_ids": doc_id}, headers=headers).json()["itens"][0]["status"] == "INDISPONIVEL"
    assert seed["db"].query(LogAuditoria).filter_by(doc_id=doc_id, acao="excluir_documento", detalhe="lixeira").count() == 1


@pytest.mark.parametrize("valor", ["0", "-1", "abc", " "])
def test_config_invalida_nunca_apaga(client, seed, scanner_registrado, monkeypatch, valor):
    monkeypatch.setenv(VAR, valor)
    doc = _upload(client, seed, scanner_registrado)
    assert _deletar(client, seed, doc).status_code == 503
    assert seed["db"].get(Documento, doc.doc_id).ativo
    assert Path(doc.caminho_storage).is_file()


def test_lixeira_restauracao_e_escopo(client, seed, scanner_registrado, monkeypatch):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    assert _deletar(client, seed, doc).status_code == 200
    h = _auth(seed["usuario"])
    itens = client.get("/documentos/lixeira", headers=h).json()["documentos"]
    assert [d["doc_id"] for d in itens] == [doc.doc_id]
    assert itens[0]["pode_restaurar"] and "hash_documento" not in itens[0] and "caminho_storage" not in itens[0]
    externo = _auth(seed["usuario_globex"])
    assert client.get("/documentos/lixeira", headers=externo).json()["documentos"] == []
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=externo).status_code == 404
    vinculo = seed["db"].get(UsuarioEquipe, seed["user_team_a"])
    vinculo.cargo_id = seed["cargo_membro"].cargo_id
    seed["db"].commit()
    assert client.get("/documentos/lixeira", headers=h).json()["documentos"] == []
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=h).status_code == 403
    vinculo.cargo_id = seed["cargo_lider"].cargo_id
    seed["db"].commit()
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=h).status_code == 200
    seed["db"].refresh(doc)
    assert doc.ativo and doc.excluido_em is None and doc.expurgo_em is None
    assert client.get(f"/documentos/censurados/{doc.doc_id}/arquivo", headers=h).content == CONTEUDO_CENSURADO
    assert seed["db"].query(LogAuditoria).filter_by(doc_id=doc.doc_id, acao="restaurar_documento", resultado="sucesso").count() == 1


def test_prazo_fixo_e_expiracao(client, seed, scanner_registrado, monkeypatch):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    assert _deletar(client, seed, doc).status_code == 200
    seed["db"].refresh(doc)
    prazo = doc.expurgo_em
    monkeypatch.setenv(VAR, "1")
    assert doc.expurgo_em == prazo
    _expirar(seed, doc)
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=_auth(seed["usuario"])).status_code == 409
    assert not doc.ativo


def test_lock_e_pendente_impedem_delete(client, seed, scanner_registrado, monkeypatch):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    with fila.travar_documento(seed["db"], doc.doc_id) as adquirido:
        assert adquirido
        assert _deletar(client, seed, doc).status_code == 409
    assert doc.ativo
    doc.status_processamento = "PROCESSANDO"
    seed["db"].commit()
    assert _deletar(client, seed, doc).status_code == 409


def test_confirmacao_stale_nao_efetua_exclusao_definitiva(client, seed, scanner_registrado, monkeypatch):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    h = _auth(seed["usuario"])
    assert client.get(f"/documentos/censurados/{doc.doc_id}", headers=h).json()["modo_exclusao"] == "lixeira"
    monkeypatch.delenv(VAR)
    assert client.delete(f"/documentos/{doc.doc_id}?modo_esperado=lixeira", headers=h).status_code == 409
    assert doc.ativo


def test_restauracao_sem_integridade_falha(client, seed, scanner_registrado, monkeypatch):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    assert _deletar(client, seed, doc).status_code == 200
    Path(doc.caminho_storage).write_bytes(CONTEUDO_PDF)
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=_auth(seed["usuario"])).status_code == 409
    assert not doc.ativo


def test_migracao_nao_inventa_datas(tmp_path):
    from app.database import garantir_schema_retencao
    engine = create_engine(f"sqlite:///{tmp_path / 'retencao.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE documentos (doc_id INTEGER PRIMARY KEY, ativo BOOLEAN NOT NULL)"))
        conn.execute(text("INSERT INTO documentos VALUES (1, true), (2, false)"))
    garantir_schema_retencao(engine)
    garantir_schema_retencao(engine)
    assert {"excluido_em", "expurgo_em", "hash_versao_lixeira"} <= {c["name"] for c in inspect(engine).get_columns("documentos")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT excluido_em, expurgo_em, hash_versao_lixeira FROM documentos")).all() == [(None, None, None), (None, None, None)]


def test_lixeira_nao_confirma_se_auditoria_falhar(client, seed, scanner_registrado, monkeypatch):
    from app.core import retencao_documentos
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    monkeypatch.setattr(retencao_documentos, "registrar", lambda *args, **kwargs: None)
    assert _deletar(client, seed, doc).status_code == 503
    seed["db"].refresh(doc)
    assert doc.ativo and doc.excluido_em is None and doc.expurgo_em is None



def test_original_alterado_nao_permite_restauracao(client, seed, scanner_registrado, monkeypatch, tmp_path):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    assert _deletar(client, seed, doc).status_code == 200
    (tmp_path / "originais" / f"{doc.hash_documento}.pdf").write_bytes(b"%PDF-1.4\nALTERADO")
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=_auth(seed["usuario"])).status_code == 409
    assert not doc.ativo


def test_arquivo_ausente_nao_impede_arquivar_mas_nao_pode_restaurar(client, seed, scanner_registrado, monkeypatch):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    Path(doc.caminho_storage).unlink()
    resposta = _deletar(client, seed, doc)
    assert resposta.status_code == 200
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=_auth(seed["usuario"])).status_code == 409
    assert not doc.ativo


def test_exclusao_legada_de_copia_preserva_referencia_na_lixeira(client, seed, scanner_registrado, monkeypatch, tmp_path):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado, compartilhar=True)
    copia = seed["db"].query(Documento).filter(Documento.doc_id != doc.doc_id).one()
    assert _deletar(client, seed, doc).status_code == 200
    antes = _arquivos(tmp_path)
    vinculo = seed["db"].get(UsuarioEquipe, seed["user_team_b"])
    vinculo.cargo_id = seed["cargo_lider"].cargo_id
    seed["db"].commit()
    monkeypatch.delenv(VAR)
    assert _deletar(client, seed, copia).status_code == 200
    assert _arquivos(tmp_path) == antes
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=_auth(seed["usuario"])).status_code == 200


def test_restaurar_aceita_nome_unico_da_fila_do_mesmo_doc(client, seed, scanner_registrado, monkeypatch):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    caminho = Path(doc.caminho_storage)
    novo = caminho.with_name(f"{doc.hash_documento}_{doc.doc_id}_{'1'*32}_tarjado.pdf")
    caminho.rename(novo)
    doc.caminho_storage = str(novo)
    seed["db"].commit()
    assert _deletar(client, seed, doc).status_code == 200
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=_auth(seed["usuario"])).status_code == 200


def test_restauracao_recusa_nome_unico_de_outro_doc(client, seed, scanner_registrado, monkeypatch):
    monkeypatch.setenv(VAR, "7")
    doc = _upload(client, seed, scanner_registrado)
    caminho = Path(doc.caminho_storage)
    novo = caminho.with_name(f"{doc.hash_documento}_{doc.doc_id+1}_{'1'*32}_tarjado.pdf")
    caminho.rename(novo)
    doc.caminho_storage = str(novo)
    seed["db"].commit()
    assert _deletar(client, seed, doc).status_code == 200
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=_auth(seed["usuario"])).status_code == 409
