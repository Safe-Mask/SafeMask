"""Upload em lote: varios PDFs numa so requisicao, com fila de processamento.

O modo distribuicao do SafeMask (servidor da empresa) comeca na ingestao em
volume: a rota aceita o lote rapido, recusa nominalmente o arquivo invalido e
deixa o scan rodar em background (fila sincrona nos testes). Trilha no
PLANO_SERVIDOR.md, fase 1.
"""

from sqlalchemy.orm import sessionmaker

from app.core.security import criar_token_jwt
from app.models.documentos import Documento
from app.models.log_auditoria import LogAuditoria
from tests.conftest import CONTEUDO_PDF

INVALIDO = b"nao-e-um-pdf"  # nome com .pdf, mas o magic bytes rejeita


def _auth(usuario):
    return {
        "Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email, 'nome': usuario.nome})}"
    }


def _fabrica_do_teste(db_session):
    """Fila sincrona com sessao NO banco do teste, sem reusar db_session.

    O worker de producao abre SessionLocal; aqui a sessao equivalente aponta
    para o SQLite temporario da suite. Nao pode ser a proprio db_session,
    porque a tarefa a fecharia ao terminar o processamento.
    """
    Fabrica = sessionmaker(bind=db_session.get_bind(), autoflush=False, autocommit=False)
    return Fabrica


def _lote(client, seed, arquivos, monkeypatch, team_id=None):
    db = seed["db"]
    monkeypatch.setattr(
        "app.routes.documentos.fabrica_sessao_trabalho",
        lambda: _fabrica_do_teste(db)(),
    )
    return client.post(
        "/documentos/upload/lote",
        headers=_auth(seed["usuario"]),
        files=arquivos,
        data={
            "team_id": str(team_id if team_id is not None else seed["equipe_a"].team_id),
            "nivel_seguranca": "1",
        },
    )


def test_lote_aceita_varios_e_fica_concluido(client, seed, scanner_registrado, monkeypatch):
    scanner_registrado([])
    resposta = _lote(
        client, seed,
        [
            ("files", ("contrato1.pdf", CONTEUDO_PDF, "application/pdf")),
            ("files", ("contrato2.pdf", CONTEUDO_PDF, "application/pdf")),
        ],
        monkeypatch,
    )

    assert resposta.status_code == 202, resposta.text
    corpo = resposta.json()
    assert corpo["total_recebido"] == 2
    assert corpo["total_aceito"] == 2
    assert all(item["doc_id"] for item in corpo["itens"])

    db = seed["db"]
    db.expire_all()
    docs = (
        db.query(Documento)
        .filter(Documento.doc_id.in_([i["doc_id"] for i in corpo["itens"]]))
        .all()
    )
    assert len(docs) == 2
    # A fila roda sincrona nos testes: cada doc sai AGUARDANDO e fica
    # CONCLUIDO com o PDF tarjado gravado.
    assert all(d.status_processamento == "CONCLUIDO" for d in docs)
    assert all(d.caminho_storage for d in docs)
    assert {d.nome_original for d in docs} == {"contrato1", "contrato2"}


def test_arquivo_invalido_nao_trava_o_lote(client, seed, scanner_registrado, monkeypatch):
    scanner_registrado([])
    resposta = _lote(
        client, seed,
        [
            ("files", ("valido.pdf", CONTEUDO_PDF, "application/pdf")),
            ("files", ("quebrado.pdf", INVALIDO, "application/pdf")),
        ],
        monkeypatch,
    )

    assert resposta.status_code == 202, resposta.text
    corpo = resposta.json()
    assert corpo["total_aceito"] == 1
    recusados = [i for i in corpo["itens"] if i["status"] == "RECUSADO"]
    aceitos = [i for i in corpo["itens"] if i["status"] == "AGUARDANDO"]
    assert len(recusados) == 1
    assert len(aceitos) == 1
    assert "PDF" in recusados[0]["motivo"]
    assert recusados[0]["doc_id"] is None

    db = seed["db"]
    db.expire_all()
    aceito = db.get(Documento, aceitos[0]["doc_id"])
    assert aceito.status_processamento == "CONCLUIDO"


def test_lote_somente_invalidos_nao_cria_documento(client, seed, monkeypatch):
    resposta = _lote(
        client, seed,
        [
            ("files", ("lixo1.pdf", INVALIDO, "application/pdf")),
            ("files", ("lixo2.pdf", INVALIDO, "application/pdf")),
        ],
        monkeypatch,
    )

    assert resposta.status_code == 202, resposta.text
    corpo = resposta.json()
    assert corpo["total_aceito"] == 0
    assert all(i["status"] == "RECUSADO" for i in corpo["itens"])

    db = seed["db"]
    db.expire_all()
    assert (
        db.query(Documento).filter(Documento.user_team_id == seed["user_team_a"]).count() == 0
    )


def test_lote_fora_da_equipe_vira_403(client, seed, monkeypatch):
    resposta = _lote(
        client, seed,
        [("files", ("contrato.pdf", CONTEUDO_PDF, "application/pdf"))],
        monkeypatch,
        team_id=seed["equipe_globex"].team_id,  # equipe de outra organizacao
    )
    assert resposta.status_code == 403
    assert resposta.json()["detail"] == "Voce nao faz parte dessa equipe."


def test_lote_acima_do_limite_vira_400(client, seed, monkeypatch):
    from app.routes.documentos import MAX_ARQUIVOS_POR_LOTE

    resposta = _lote(
        client, seed,
        [
            ("files", (f"arquivo_{n}.pdf", CONTEUDO_PDF, "application/pdf"))
            for n in range(MAX_ARQUIVOS_POR_LOTE + 1)
        ],
        monkeypatch,
    )
    assert resposta.status_code == 400
    assert "Limite" in resposta.json()["detail"]


def test_lote_registra_auditoria_com_detalhe(client, seed, scanner_registrado, monkeypatch):
    scanner_registrado([])
    resposta = _lote(
        client, seed,
        [
            ("files", ("contrato1.pdf", CONTEUDO_PDF, "application/pdf")),
            ("files", ("quebrado.pdf", INVALIDO, "application/pdf")),
        ],
        monkeypatch,
    )

    assert resposta.status_code == 202
    corpo = resposta.json()
    db = seed["db"]
    db.expire_all()
    eventos = (
        db.query(LogAuditoria)
        .filter_by(acao="upload_documento", user_id=seed["usuario"].user_id)
        .all()
    )
    aceitos = [i for i in corpo["itens"] if i["status"] == "AGUARDANDO"]
    assert {e.doc_id for e in eventos} == {i["doc_id"] for i in aceitos}
    assert all(e.detalhe == "lote_aguardando" for e in eventos)


def test_falha_no_scan_marca_o_doc_como_erro(client, seed, scanner_registrado, monkeypatch):
    """Arquivo aceito, scan estourando: doc termina ERRO e fica visivel."""
    scanner = scanner_registrado([])

    def scan_quebrado(*args, **kwargs):
        raise RuntimeError("falha de OCR")

    original = scanner.scan_and_save
    scanner.scan_and_save = scan_quebrado

    resposta = _lote(
        client, seed,
        [("files", ("contrato.pdf", CONTEUDO_PDF, "application/pdf"))],
        monkeypatch,
    )

    assert resposta.status_code == 202
    doc_id = resposta.json()["itens"][0]["doc_id"]
    db = seed["db"]
    db.expire_all()
    assert db.get(Documento, doc_id).status_processamento == "ERRO"
    scanner.scan_and_save = original


def test_recupera_fila_pendente_e_interrompida_sem_duplicar(client, seed, scanner_registrado, monkeypatch):
    from app.core import fila
    from app.routes import documentos as rotas

    scanner = scanner_registrado([])
    fila.definir_agendador(lambda *args: None)
    resposta = _lote(client, seed, [
        ("files", ("pendente.pdf", CONTEUDO_PDF, "application/pdf")),
        ("files", ("interrompido.pdf", CONTEUDO_PDF, "application/pdf")),
    ], monkeypatch)
    assert resposta.status_code == 202
    ids = [i["doc_id"] for i in resposta.json()["itens"]]
    db = seed["db"]
    db.get(Documento, ids[1]).status_processamento = "PROCESSANDO"
    db.commit()
    fila.definir_agendador(lambda funcao, *args: funcao(*args))
    rotas.recuperar_fila()
    rotas.recuperar_fila()
    db.expire_all()
    assert scanner.chamadas == 2
    assert db.query(Documento).count() == 2
    assert all(db.get(Documento, i).status_processamento == "CONCLUIDO" for i in ids)


def test_status_individual_e_reprocessamento_seguro(client, seed, scanner_registrado, monkeypatch):
    from app.routes import documentos as rotas

    scanner = scanner_registrado([])
    original = scanner.scan_and_save

    def falhar(*args, **kwargs):
        raise RuntimeError("erro OCR com detalhes internos")

    monkeypatch.setattr(scanner, "scan_and_save", falhar)
    resposta = _lote(client, seed, [("files", ("com-falha.pdf", CONTEUDO_PDF, "application/pdf"))], monkeypatch)
    doc_id = resposta.json()["itens"][0]["doc_id"]
    params = [("doc_ids", doc_id)]
    status = client.get("/documentos/fila/status", params=params, headers=_auth(seed["usuario"]))
    assert status.status_code == 200
    item = status.json()["itens"][0]
    assert item["status"] == "ERRO"
    assert item["motivo"] and "detalhes internos" not in item["motivo"]
    assert item["pode_reprocessar"] is True
    negado = client.get("/documentos/fila/status", params=params, headers=_auth(seed["usuario_globex"]))
    assert negado.json()["itens"][0]["status"] == "INDISPONIVEL"
    url = f"/documentos/fila/{doc_id}/reprocessar"
    assert client.post(url, headers=_auth(seed["usuario_globex"])).status_code == 404
    arquivo = next(rotas.ORIGINAIS_DIR.iterdir())
    arquivo.write_bytes(b"adulterado")
    assert client.post(url, headers=_auth(seed["usuario"])).status_code == 409
    arquivo.write_bytes(CONTEUDO_PDF)
    monkeypatch.setattr(scanner, "scan_and_save", original)
    assert client.post(url, headers=_auth(seed["usuario"])).status_code == 202
    db = seed["db"]
    db.expire_all()
    assert db.query(Documento).count() == 1
    assert db.get(Documento, doc_id).status_processamento == "CONCLUIDO"
    assert client.post(url, headers=_auth(seed["usuario"])).status_code == 409
    concluido = client.get("/documentos/fila/status", params=params, headers=_auth(seed["usuario"])).json()["itens"][0]
    assert concluido["status"] == "CONCLUIDO"
    assert concluido["motivo"] is None


def test_lifespan_reagenda_automaticamente_lote_persistido(client, seed, scanner_registrado, monkeypatch):
    from fastapi.testclient import TestClient

    from app.core import fila
    from app.main import app

    scanner_registrado([])
    fila.definir_agendador(lambda *args: None)
    resposta = _lote(client, seed, [("files", ("reinicio.pdf", CONTEUDO_PDF, "application/pdf"))], monkeypatch)
    doc_id = resposta.json()["itens"][0]["doc_id"]
    fila.definir_agendador(lambda funcao, *args: funcao(*args))
    with TestClient(app) as reiniciado:
        status = reiniciado.get("/documentos/fila/status", params=[("doc_ids", doc_id)], headers=_auth(seed["usuario"]))
        assert status.json()["itens"][0]["status"] == "CONCLUIDO"
    seed["db"].expire_all()
    assert seed["db"].query(Documento).count() == 1


def test_recuperacao_nao_duplica_scan_que_ainda_esta_do_outro_worker(client, seed, scanner_registrado, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from app.core import fila
    from app.routes import documentos as rotas

    scanner = scanner_registrado([])
    original = scanner.scan_and_save
    iniciou = Event()
    terminar = Event()

    def scan_em_andamento(*args, **kwargs):
        iniciou.set()
        assert terminar.wait(timeout=5)
        return original(*args, **kwargs)

    monkeypatch.setattr(scanner, "scan_and_save", scan_em_andamento)
    fila.definir_agendador(lambda *args: None)
    resposta = _lote(client, seed, [("files", ("concorrente.pdf", CONTEUDO_PDF, "application/pdf"))], monkeypatch)
    doc_id = resposta.json()["itens"][0]["doc_id"]
    fila.definir_agendador(lambda funcao, *args: funcao(*args))
    with ThreadPoolExecutor(max_workers=1) as executor:
        futuro = executor.submit(rotas.processar_upload_da_fila, doc_id)
        try:
            assert iniciou.wait(timeout=5)
            rotas.recuperar_fila()
        finally:
            terminar.set()
        futuro.result(timeout=5)
    assert scanner.chamadas == 1
    seed["db"].expire_all()
    assert seed["db"].query(Documento).count() == 1
    assert seed["db"].get(Documento, doc_id).status_processamento == "CONCLUIDO"


def test_schema_da_fila_e_idempotente_e_preserva_registro_legado(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text

    from app import database

    engine = create_engine(f"sqlite:///{tmp_path / 'legado.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE documentos (doc_id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO documentos (doc_id) VALUES (42)"))
    monkeypatch.setattr(database, "engine", engine)
    database.garantir_schema_fila()
    database.garantir_schema_fila()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT doc_id, fila_lote, erro_processamento FROM documentos")).all() == [(42, 0, None)]
    engine.dispose()


def test_recuperacao_so_reagenda_lote_com_evidencia(client, seed, documento, scanner_registrado, monkeypatch):
    from app.core import fila
    from app.routes import documentos as rotas

    scanner = scanner_registrado([])
    fila.definir_agendador(lambda *args: None)
    resposta = _lote(client, seed, [("files", ("lote-legado.pdf", CONTEUDO_PDF, "application/pdf"))], monkeypatch)
    doc_id = resposta.json()["itens"][0]["doc_id"]
    db = seed["db"]
    legado = db.get(Documento, doc_id)
    legado.fila_lote = False  # lote anterior à migração, com evento lote_aguardando
    legado.status_processamento = "PROCESSANDO"
    suspeitos = [documento(seed["user_team_a"], hash_documento=legado.hash_documento,
                           status_processamento=estado, fila_lote=False)
                 for estado in ("AGUARDANDO", "PROCESSANDO")]
    db.add_all(suspeitos)
    db.commit()
    ids_suspeitos = [d.doc_id for d in suspeitos]
    fila.definir_agendador(lambda f, *args: f(*args))
    rotas.recuperar_fila()
    for id_suspeito in ids_suspeitos:
        rotas.processar_upload_da_fila(id_suspeito, True)
    db.expire_all()
    assert scanner.chamadas == 1
    assert db.get(Documento, doc_id).status_processamento == "CONCLUIDO"
    assert [db.get(Documento, i).status_processamento for i in ids_suspeitos] == ["AGUARDANDO", "PROCESSANDO"]
    estados = client.get("/documentos/fila/status", params=[("doc_ids", i) for i in ids_suspeitos], headers=_auth(seed["usuario"]))
    assert all(item["status"] == "INDISPONIVEL" for item in estados.json()["itens"])


def test_lotes_de_mesmo_hash_preservam_revisao_legada_e_saida_por_documento(client, seed, documento, scanner_registrado, monkeypatch):
    import hashlib
    from pathlib import Path

    from app.routes import documentos as rotas

    scanner = scanner_registrado([])
    scan = scanner.scan_and_save

    def _scan(*args, **kwargs):
        resultado = scan(*args, **kwargs)
        Path(kwargs["documento"].caminho_storage).write_bytes(f"%PDF-versao-equipe-{kwargs['user_team_id']}".encode())
        return resultado

    monkeypatch.setattr(scanner, "scan_and_save", _scan)
    digest = hashlib.sha256(CONTEUDO_PDF).hexdigest()
    legado = rotas.CENSURADOS_DIR / f"{digest}_tarjado.pdf"
    legado.write_bytes(b"%PDF-revisao-legada")
    db = seed["db"]
    doc_legado = documento(seed["user_team_a"], hash_documento=digest, caminho_storage=str(legado))
    db.add(doc_legado)
    db.commit()
    id_legado = doc_legado.doc_id
    ids = []
    for equipe in (seed["equipe_a"], seed["equipe_b"]):
        resposta = _lote(client, seed, [("files", ("mesmo.pdf", CONTEUDO_PDF, "application/pdf"))], monkeypatch, team_id=equipe.team_id)
        assert resposta.status_code == 202
        ids.append(resposta.json()["itens"][0]["doc_id"])
    db.expire_all()
    docs = [db.get(Documento, i) for i in ids]
    assert len({d.caminho_storage for d in docs}) == 2
    assert all(Path(d.caminho_storage) != legado for d in docs)
    assert legado.read_bytes() == b"%PDF-revisao-legada"
    for d in docs:
        resp = client.get(f"/documentos/censurados/{d.doc_id}/arquivo", headers=_auth(seed["usuario"]))
        assert resp.status_code == 200
        assert resp.content == f"%PDF-versao-equipe-{d.user_team_id}".encode()
    Path(docs[0].caminho_storage).unlink()
    assert client.get(f"/documentos/censurados/{ids[0]}/arquivo", headers=_auth(seed["usuario"])).status_code == 404
    legado.unlink()
    assert client.get(f"/documentos/censurados/{id_legado}/arquivo", headers=_auth(seed["usuario"])).status_code == 404


def test_lote_pendente_ou_erro_nao_entrega_versao_derivada(client, seed, scanner_registrado, monkeypatch):
    import hashlib

    from app.core import fila
    from app.routes import documentos as rotas

    scanner_registrado([])
    fila.definir_agendador(lambda *args: None)
    resposta = _lote(client, seed, [("files", ("aguarda.pdf", CONTEUDO_PDF, "application/pdf"))], monkeypatch)
    doc_id = resposta.json()["itens"][0]["doc_id"]
    digest = hashlib.sha256(CONTEUDO_PDF).hexdigest()
    (rotas.CENSURADOS_DIR / f"{digest}_tarjado.pdf").write_bytes(b"%PDF-outra-revisao")
    db = seed["db"]
    for estado in ("AGUARDANDO", "PROCESSANDO", "ERRO"):
        db.get(Documento, doc_id).status_processamento = estado
        db.commit()
        assert client.get(f"/documentos/censurados/{doc_id}/arquivo", headers=_auth(seed["usuario"])).status_code in (404, 409)
        assert client.get(f"/documentos/{doc_id}/parcial", headers=_auth(seed["usuario"])).status_code in (404, 409)


def test_migracao_fila_preserva_classificacao_quando_auditoria_expira(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text

    from app import database

    engine = create_engine(f"sqlite:///{tmp_path / 'fila-legada.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE documentos (doc_id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO documentos (doc_id) VALUES (42), (43)"))
        conn.execute(text("CREATE TABLE log_auditoria (doc_id INTEGER, acao TEXT, detalhe TEXT)"))
        conn.execute(text("INSERT INTO log_auditoria VALUES (42, 'upload_documento', 'lote_aguardando'), (43, 'upload_documento', NULL)"))
    monkeypatch.setattr(database, "engine", engine)
    database.garantir_schema_fila()
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM log_auditoria"))
    database.garantir_schema_fila()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT doc_id, fila_lote FROM documentos ORDER BY doc_id")).all() == [(42, 1), (43, 0)]
    engine.dispose()


def test_worker_recusa_original_adulterado_antes_do_scanner_com_evento(client, seed, scanner_registrado, monkeypatch):
    from app.core import fila, logs_operacionais
    from app.routes import documentos as rotas

    scanner = scanner_registrado([])
    mensagens = []
    monkeypatch.setattr(logs_operacionais.logger, "log", lambda nivel, mensagem, **kw: mensagens.append(mensagem))
    fila.definir_agendador(lambda *args: None)
    resposta = _lote(client, seed, [("files", ("teste.pdf", CONTEUDO_PDF, "application/pdf"))], monkeypatch)
    assert resposta.status_code == 202
    doc_id = resposta.json()["itens"][0]["doc_id"]
    doc = seed["db"].get(Documento, doc_id)
    (rotas.ORIGINAIS_DIR / f"{doc.hash_documento}.pdf").write_bytes(b"%PDF-adulterado")
    rotas.processar_upload_da_fila(doc_id)
    seed["db"].refresh(doc)
    assert doc.status_processamento == "ERRO"
    assert doc.erro_processamento == "original_indisponivel"
    assert not doc.caminho_storage and doc.hash_censurado is None
    assert scanner.chamadas == 0
    assert any('"acao":"integridade_processamento_lote"' in msg and '"motivo":"integridade_invalida"' in msg
               for msg in mensagens)
    assert not any("adulterado" in msg for msg in mensagens)
