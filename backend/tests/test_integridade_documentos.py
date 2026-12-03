"""Integridade do artefato no momento da entrega, sem confiar em legado."""
import hashlib
from pathlib import Path

import pytest

from app.core.security import criar_token_jwt
from app.models.documentos import Documento
from app.models.log_auditoria import LogAuditoria
from app.routes import documentos as rotas
from tests.conftest import CONTEUDO_CENSURADO, CONTEUDO_PDF


def _auth(usuario):
    return {"Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email, 'nome': usuario.nome})}"}


def _upload(client, seed, scanner_registrado, *, equipe=None, usuario=None, itens=()):
    scanner = scanner_registrado(itens)
    resposta = client.post("/documentos/upload", headers=_auth(usuario or seed["usuario"]),
                           files={"file": ("teste.pdf", CONTEUDO_PDF, "application/pdf")},
                           data={"titulo": "Teste", "teams": f"[{(equipe or seed['equipe_a']).team_id}]"})
    assert resposta.status_code == 201, resposta.text
    return seed["db"].get(Documento, resposta.json()["doc_id"]), scanner


@pytest.mark.parametrize("rota,versao", [
    ("/{id}/original", "original"), ("/{id}/parcial", "original"),
    ("/censurados/{id}/arquivo", "censurado"),
])
@pytest.mark.parametrize("alteracao", ["alterado", "ausente"])
def test_entrega_recusa_arquivo_adulterado_ou_ausente(client, seed, scanner_registrado, rota, versao, alteracao):
    doc, _ = _upload(client, seed, scanner_registrado)
    assert doc.hash_censurado == hashlib.sha256(CONTEUDO_CENSURADO).hexdigest()
    url = "/documentos" + rota.format(id=doc.doc_id)
    caminho = rotas.ORIGINAIS_DIR / f"{doc.hash_documento}.pdf" if versao == "original" else Path(doc.caminho_storage)
    esperado = CONTEUDO_PDF if versao == "original" else CONTEUDO_CENSURADO
    resp = client.get(url, headers=_auth(seed["usuario"]))
    assert resp.status_code == 200 and resp.content == esperado
    if alteracao == "alterado":
        caminho.write_bytes(b"%PDF-1.4\nbytes adulterados\n")
    else:
        caminho.unlink()
    resp = client.get(url, headers=_auth(seed["usuario"]))
    assert resp.status_code == (409 if alteracao == "alterado" else 404)
    evento = seed["db"].query(LogAuditoria).filter_by(doc_id=doc.doc_id).order_by(LogAuditoria.log_id.desc()).first()
    assert evento.resultado == "negado" and evento.detalhe.startswith("integridade_")
    assert "bytes adulterados" not in resp.text


def test_legado_sem_hash_de_versao_nao_e_promovido_e_estrito_recusa(client, seed, documento, monkeypatch):
    digest = hashlib.sha256(CONTEUDO_PDF).hexdigest()
    caminho = rotas.CENSURADOS_DIR / f"{digest}_tarjado.pdf"
    caminho.write_bytes(CONTEUDO_CENSURADO)
    doc = documento(seed["user_team_a"], hash_documento=digest, caminho_storage=str(caminho))
    seed["db"].add(doc)
    seed["db"].commit()
    url = f"/documentos/censurados/{doc.doc_id}/arquivo"
    resp = client.get(url, headers=_auth(seed["usuario"]))
    assert resp.status_code == 200 and resp.content == CONTEUDO_CENSURADO
    assert resp.headers["X-SafeMask-Integridade"] == "legado-nao-verificado"
    seed["db"].refresh(doc)
    assert doc.hash_censurado is None
    evento = seed["db"].query(LogAuditoria).filter_by(doc_id=doc.doc_id).order_by(LogAuditoria.log_id.desc()).first()
    assert evento.detalhe == "integridade_legado_nao_verificado"
    monkeypatch.setenv("SAFEMASK_INTEGRIDADE_ESTRITA", "true")
    resp = client.get(url, headers=_auth(seed["usuario"]))
    assert resp.status_code == 409 and resp.headers["content-type"].startswith("application/json")


def test_revisoes_do_mesmo_original_em_tenants_diferentes_nao_sobrescrevem(client, seed, scanner_registrado, monkeypatch):
    primeiro, scanner = _upload(client, seed, scanner_registrado)
    primeira_saida = Path(primeiro.caminho_storage)
    # Segundo tenant envia mesmos bytes de original; resultado de revisão diferente.
    original_scan = scanner.scan_and_save
    def outro_scan(*a, **kw):
        resultado = original_scan(*a, **kw)
        doc = kw["db"].get(Documento, resultado["doc_id"])
        Path(doc.caminho_storage).write_bytes(b"%PDF-1.4\nOutra revisao\n")
        return resultado
    monkeypatch.setattr(scanner, "scan_and_save", outro_scan)
    monkeypatch.setattr(rotas, "get_scanner", lambda: scanner)
    resp = client.post("/documentos/upload", headers=_auth(seed["usuario_globex"]),
                       files={"file": ("teste.pdf", CONTEUDO_PDF, "application/pdf")},
                       data={"titulo": "Outro", "teams": f"[{seed['equipe_globex'].team_id}]"})
    assert resp.status_code == 201, resp.text
    segundo = seed["db"].get(Documento, resp.json()["doc_id"])
    assert Path(segundo.caminho_storage) != primeira_saida
    assert primeiro.hash_censurado != segundo.hash_censurado
    assert primeira_saida.read_bytes() == CONTEUDO_CENSURADO
    assert client.get(f"/documentos/censurados/{primeiro.doc_id}/arquivo",
                      headers=_auth(seed["usuario_globex"])).status_code == 404


def test_resposta_entrega_mesmos_bytes_verificados_mesmo_apos_troca_no_storage(client, seed, scanner_registrado, monkeypatch):
    doc, _ = _upload(client, seed, scanner_registrado)
    caminho = Path(doc.caminho_storage)
    real = rotas.registrar
    def durante_auditoria(*a, **kw):
        if len(a) > 3 and a[3] == "ver_censurado":
            caminho.write_bytes(b"%PDF-1.4\nSUBSTITUIDO\n")
        return real(*a, **kw)
    monkeypatch.setattr(rotas, "registrar", durante_auditoria)
    resp = client.get(f"/documentos/censurados/{doc.doc_id}/arquivo", headers=_auth(seed["usuario"]))
    assert resp.status_code == 200 and resp.content == CONTEUDO_CENSURADO
    assert caminho.read_bytes() != CONTEUDO_CENSURADO


def test_parcial_usa_snapshot_original_verificado_e_recusa_tamper(client, seed, scanner_registrado, monkeypatch):
    doc, scanner = _upload(client, seed, scanner_registrado, equipe=seed["equipe_b"], itens=[(3, 1)])
    caminho = rotas.ORIGINAIS_DIR / f"{doc.hash_documento}.pdf"
    real = scanner.gerar_pdf_parcial
    def durante_derivacao(*a, **kw):
        caminho.write_bytes(b"%PDF-1.4\nSUBSTITUIDO\n")
        assert Path(kw["file_path"]).read_bytes() == CONTEUDO_PDF
        assert Path(kw["file_path"]) != caminho
        return real(*a, **kw)
    monkeypatch.setattr(scanner, "gerar_pdf_parcial", durante_derivacao)
    url = f"/documentos/{doc.doc_id}/parcial"
    assert client.get(url, headers=_auth(seed["usuario"])).status_code == 200
    assert client.get(url, headers=_auth(seed["usuario"])).status_code == 409


def test_upload_falha_sem_sobrescrever_original_adulterado(client, seed, scanner_registrado):
    doc, _ = _upload(client, seed, scanner_registrado)
    original = rotas.ORIGINAIS_DIR / f"{doc.hash_documento}.pdf"
    original.write_bytes(b"%PDF-adulterado")
    resp = client.post("/documentos/upload", headers=_auth(seed["usuario"]),
                       files={"file": ("teste.pdf", CONTEUDO_PDF, "application/pdf")},
                       data={"titulo": "Outro", "teams": f"[{seed['equipe_a'].team_id}]"})
    assert resp.status_code == 409
    assert original.read_bytes() == b"%PDF-adulterado"
    assert seed["db"].query(Documento).count() == 1


def test_censurado_novo_ausente_nao_recai_em_revisao_legada(client, seed, scanner_registrado):
    doc, _ = _upload(client, seed, scanner_registrado)
    Path(doc.caminho_storage).unlink()
    legado = rotas.CENSURADOS_DIR / f"{doc.hash_documento}_tarjado.pdf"
    legado.write_bytes(CONTEUDO_CENSURADO)
    resp = client.get(f"/documentos/censurados/{doc.doc_id}/arquivo", headers=_auth(seed["usuario"]))
    assert resp.status_code == 404


def test_parcial_recusa_referencia_malformada(client, seed, scanner_registrado):
    doc, scanner = _upload(client, seed, scanner_registrado, equipe=seed["equipe_b"], itens=[(3, 1)])
    doc.hash_censurado = ""
    seed["db"].commit()
    resp = client.get(f"/documentos/{doc.doc_id}/parcial", headers=_auth(seed["usuario"]))
    assert resp.status_code == 409 and scanner.chamadas_parcial == 0


def test_arquivo_legado_com_caminho_ausente_nunca_recai_em_revisao_de_outro_doc(client, seed, documento):
    digest = hashlib.sha256(CONTEUDO_PDF).hexdigest()
    legado = rotas.CENSURADOS_DIR / f"{digest}_tarjado.pdf"
    legado.write_bytes(CONTEUDO_CENSURADO)
    doc = documento(seed["user_team_a"], hash_documento=digest,
                    caminho_storage=str(legado.with_name(f"{digest}_999_{'1'*32}_tarjado.pdf")))
    seed["db"].add(doc)
    seed["db"].commit()
    assert client.get(f"/documentos/censurados/{doc.doc_id}/arquivo",
                      headers=_auth(seed["usuario"])).status_code == 404


def test_rollback_do_upload_nao_publica_versao_nova_e_preserva_antiga(client, seed, scanner_registrado, monkeypatch):
    doc, _ = _upload(client, seed, scanner_registrado)
    anteriores = {p.name: p.read_bytes() for p in rotas.CENSURADOS_DIR.iterdir()}
    def falha(*a, **kw):
        raise RuntimeError("Falha antes de commit")
    monkeypatch.setattr(rotas, "duplicar_itens_sensiveis", falha)
    resp = client.post("/documentos/upload", headers=_auth(seed["usuario"]),
                       files={"file": ("teste.pdf", CONTEUDO_PDF, "application/pdf")},
                       data={"titulo": "Outro", "teams": f"[{seed['equipe_a'].team_id}]"})
    assert resp.status_code == 500
    assert seed["db"].query(Documento).count() == 1
    assert seed["db"].get(Documento, doc.doc_id).hash_censurado == hashlib.sha256(CONTEUDO_CENSURADO).hexdigest()
    assert {p.name: p.read_bytes() for p in rotas.CENSURADOS_DIR.iterdir()} == anteriores


def test_salvar_censurado_usa_hash_dos_bytes_enviados_e_recusa_tamper(client, seed):
    resp = client.post("/documentos/salvar-censurado", headers=_auth(seed["usuario"]),
                       files={"file": ("versao.pdf", CONTEUDO_PDF, "application/pdf")},
                       data={"titulo": "Tarjado", "nivel_seguranca": 1, "teams": f"[{seed['equipe_a'].team_id}]"})
    assert resp.status_code == 201, resp.text
    doc = seed["db"].query(Documento).one()
    assert doc.hash_censurado == doc.hash_documento == hashlib.sha256(CONTEUDO_PDF).hexdigest()
    caminho = Path(doc.caminho_storage)
    caminho.write_bytes(b"%PDF-adulterado")
    assert client.get(f"/documentos/censurados/{doc.doc_id}/arquivo",
                      headers=_auth(seed["usuario"])).status_code == 409


def test_lixeira_nao_promove_nova_versao_ja_adulterada(client, seed, scanner_registrado, monkeypatch):
    monkeypatch.setenv("SAFEMASK_RETENCAO_DOCUMENTOS_DIAS", "7")
    doc, _ = _upload(client, seed, scanner_registrado)
    Path(doc.caminho_storage).write_bytes(b"%PDF-adulterado")
    resp = client.delete(f"/documentos/{doc.doc_id}?modo=lixeira", headers=_auth(seed["usuario"]))
    assert resp.status_code == 200, resp.text
    assert client.post(f"/documentos/{doc.doc_id}/restaurar", headers=_auth(seed["usuario"])).status_code == 409


@pytest.mark.parametrize("estrita", ["false", "true"])
def test_legado_salvar_censurado_com_hash_da_ingestao_verifica_sem_backfill(
    client, seed, documento, monkeypatch, estrita,
):
    monkeypatch.setenv("SAFEMASK_INTEGRIDADE_ESTRITA", estrita)
    # O endpoint histórico salvava exatamente os bytes recebidos sob hash.pdf.
    digest = hashlib.sha256(CONTEUDO_PDF).hexdigest()
    caminho = rotas.CENSURADOS_DIR / f"{digest}.pdf"
    caminho.write_bytes(CONTEUDO_PDF)
    doc = documento(seed["user_team_a"], hash_documento=digest, caminho_storage=str(caminho))
    seed["db"].add(doc)
    seed["db"].commit()
    url = f"/documentos/censurados/{doc.doc_id}/arquivo"
    resp = client.get(url, headers=_auth(seed["usuario"]))
    assert resp.status_code == 200 and resp.content == CONTEUDO_PDF
    assert resp.headers["X-SafeMask-Integridade"] == "verificado"
    assert seed["db"].get(Documento, doc.doc_id).hash_censurado is None
    caminho.write_bytes(b"%PDF-1.4\nTROCADO")
    resp = client.get(url, headers=_auth(seed["usuario"]))
    assert resp.status_code == 409 and "TROCADO" not in resp.text
    evento = seed["db"].query(LogAuditoria).filter_by(doc_id=doc.doc_id).order_by(LogAuditoria.log_id.desc()).first()
    assert evento.resultado == "negado" and evento.detalhe == "integridade_hash_divergente"


@pytest.mark.parametrize("nome", ["hash.pdf", "hash_tarjado.pdf"])
def test_legado_sem_referencia_explicita_nao_escolhe_arquivo_de_outro_registro(
    client, seed, documento, nome,
):
    digest = hashlib.sha256(CONTEUDO_PDF).hexdigest()
    caminho = rotas.CENSURADOS_DIR / nome.replace("hash", digest)
    caminho.write_bytes(CONTEUDO_PDF)
    doc = documento(seed["user_team_a"], hash_documento=digest, caminho_storage="")
    seed["db"].add(doc)
    seed["db"].commit()
    url = f"/documentos/censurados/{doc.doc_id}/arquivo"
    assert client.get(url, headers=_auth(seed["usuario"])).status_code == 404


def test_legado_caminho_externo_nao_entrega_arquivo_fora_do_volume(client, seed, documento, tmp_path):
    digest = hashlib.sha256(CONTEUDO_PDF).hexdigest()
    caminho = tmp_path / f"{digest}_tarjado.pdf"
    caminho.write_bytes(CONTEUDO_PDF)
    doc = documento(seed["user_team_a"], hash_documento=digest, caminho_storage=str(caminho))
    seed["db"].add(doc)
    seed["db"].commit()
    url = f"/documentos/censurados/{doc.doc_id}/arquivo"
    resp = client.get(url, headers=_auth(seed["usuario"]))
    assert resp.status_code == 404


def test_integridade_ingestao_gera_evento_operacional_controlado(client, seed, scanner_registrado, monkeypatch):
    from app.core import logs_operacionais

    mensagens = []
    monkeypatch.setattr(logs_operacionais.logger, "log", lambda nivel, mensagem, **kw: mensagens.append(mensagem))
    doc, _ = _upload(client, seed, scanner_registrado)
    (rotas.ORIGINAIS_DIR / f"{doc.hash_documento}.pdf").write_bytes(b"%PDF-adulterado")
    resp = client.post("/documentos/upload", headers=_auth(seed["usuario"]),
                       files={"file": ("teste.pdf", CONTEUDO_PDF, "application/pdf")},
                       data={"titulo": "Outro", "teams": f"[{seed['equipe_a'].team_id}]"})
    assert resp.status_code == 409
    assert any('"acao":"integridade_ingestao"' in msg and '"motivo":"integridade_invalida"' in msg
               for msg in mensagens)
    assert not any("adulterado" in msg for msg in mensagens)


def test_pdf_real_range_verificado_limpa_snapshot(client, seed, monkeypatch):
    resp = client.post("/documentos/salvar-censurado", headers=_auth(seed["usuario"]),
                       files={"file": ("versao.pdf", CONTEUDO_PDF, "application/pdf")},
                       data={"titulo": "Tarjado", "nivel_seguranca": 1, "teams": f"[{seed['equipe_a'].team_id}]"})
    assert resp.status_code == 201, resp.text
    doc = seed["db"].query(Documento).one()
    caminhos = []
    real = rotas.responder_arquivo

    def capturar(caminho, *args, **kwargs):
        assert caminho.read_bytes() == CONTEUDO_PDF
        caminhos.append(caminho)
        return real(caminho, *args, **kwargs)

    monkeypatch.setattr(rotas, "responder_arquivo", capturar)
    url = f"/documentos/censurados/{doc.doc_id}/arquivo"
    resp = client.get(url, headers={**_auth(seed["usuario"]), "Range": "bytes=0-15"})
    assert resp.status_code == 206
    assert resp.headers["X-SafeMask-Integridade"] == "verificado"
    assert resp.content == CONTEUDO_PDF[:16]
    assert resp.headers["content-range"] == f"bytes 0-15/{len(CONTEUDO_PDF)}"
    assert len(caminhos) == 1 and not caminhos[0].parent.exists()
