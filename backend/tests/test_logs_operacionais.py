"""Verifica linhas JSON reais, sem copiar dados livres para logs do SafeMask."""
import io
import json
import logging
from datetime import datetime

import pytest
from fastapi import HTTPException
from sib_api_v3_sdk import TransactionalEmailsApi
from sib_api_v3_sdk.rest import ApiException
from sqlalchemy import text
from test_scan_salva_tarjas import _pdf_com_cpf

from app import database
from app.core import autorizacao, fila, retencao_auditoria, uploads
from app.core.email import enviar_email_recuperacao
from scanner.scanner import DocumentScanner, configuracoes_regex


@pytest.fixture
def saida_operacional():
    """Captura a saida do handler real, nao uma copia do serializador."""
    logger = logging.getLogger("safemask.operacional.json")
    saida = io.StringIO()
    handlers = [(h, h.setStream(saida)) for h in logger.handlers
                if isinstance(h, logging.StreamHandler)]
    try:
        yield saida
    finally:
        for handler, stream in handlers:
            handler.setStream(stream)


def _eventos(saida):
    eventos = [json.loads(linha) for linha in saida.getvalue().splitlines()]
    for evento in eventos:
        assert set(evento) == {
            "schema_version", "data_hora", "tipo", "nivel", "acao",
            "resultado", "contexto", "motivo", "duracao_ms",
        }
        assert evento["schema_version"] == 1
        assert evento["tipo"] == "operacional"
        assert datetime.fromisoformat(evento["data_hora"]).utcoffset().total_seconds() == 0
        assert set(evento["contexto"]) == {
            "log_id", "user_id", "doc_id", "team_id", "cargo_id", "alvo_user_id",
        }
        assert all(v is None or (type(v) is int and v > 0)
                   for v in evento["contexto"].values())
    return eventos


def test_env_invalido_nao_vaza_e_preserva_defaults(monkeypatch, caplog, saida_operacional):
    segredo = "valor-ficticio\nTOKEN-NAO-LOGAR"
    monkeypatch.setenv("AUDITORIA_RETENCAO_DIAS", segredo)
    monkeypatch.setenv("SAFEMASK_NIVEL_MIN_DESCENSURA", segredo)
    assert retencao_auditoria.retencao_dias() == 365
    assert autorizacao.nivel_min_descensura() == 3
    assert "TOKEN-NAO-LOGAR" not in caplog.text + saida_operacional.getvalue()
    assert [(e["acao"], e["nivel"], e["resultado"]) for e in _eventos(saida_operacional)] == [
        ("configuracao_retencao_auditoria_invalida", "WARNING", "erro"),
        ("configuracao_descensura_invalida", "WARNING", "erro"),
    ]


def test_fila_falha_sem_excecao_ou_argumento(monkeypatch, caplog, saida_operacional):
    def falha(_funcao, *_args):
        raise RuntimeError("token-ficticio-no-backtrace")
    fila.definir_agendador(falha)
    try:
        fila.agendar(lambda _x: None, "argumento-privado")
    finally:
        fila.definir_agendador(None)
    assert "token-ficticio-no-backtrace" not in caplog.text + saida_operacional.getvalue()
    evento, = _eventos(saida_operacional)
    assert (evento["acao"], evento["nivel"], evento["motivo"]) == (
        "agendar_processamento", "ERROR", "indisponibilidade")


def test_pdf_recusado_sem_texto_da_excecao(monkeypatch, caplog, saida_operacional):
    # O parser externo pode carregar dados do PDF no texto do erro.
    def falha(*_args):
        raise RuntimeError("conteudo-pdf-ficticio-privado")
    monkeypatch.setattr(uploads.pdfplumber, "open", falha)
    with pytest.raises(HTTPException) as exc:
        uploads.validar_estrutura_pdf(b"%PDF-1.4")
    assert exc.value.status_code == 400
    assert "conteudo-pdf-ficticio-privado" not in caplog.text + saida_operacional.getvalue()
    evento, = _eventos(saida_operacional)
    assert (evento["acao"], evento["resultado"], evento["motivo"]) == (
        "validar_pdf", "negado", "arquivo_invalido")


@pytest.mark.parametrize("falhar", [False, True])
def test_email_nao_expoe_destinatario_token_ou_resposta(monkeypatch, caplog, saida_operacional, falhar):
    # Substitui somente o envio de rede; a montagem real do e-mail permanece.
    def enviar(_cliente, mensagem):
        assert "token-ficticio-privado" in mensagem.text_content
        assert mensagem.to == [{"email": "privado-ficticio@example.test"}]
        if falhar:
            raise ApiException(status=500, reason="corpo-resposta-privado")
    monkeypatch.setattr(TransactionalEmailsApi, "send_transac_email", enviar)
    args = ("privado-ficticio@example.test", "nome-ficticio-privado", "token-ficticio-privado")
    if falhar:
        with pytest.raises(ApiException):
            enviar_email_recuperacao(*args)
    else:
        enviar_email_recuperacao(*args)
    texto = caplog.text + saida_operacional.getvalue()
    assert all(valor not in texto for valor in (*args, "corpo-resposta-privado"))
    evento, = _eventos(saida_operacional)
    assert evento["acao"] == "enviar_email_recuperacao"
    assert evento["resultado"] == ("erro" if falhar else "sucesso")


def test_consulta_lenta_loga_duracao_sem_sql(monkeypatch, caplog, saida_operacional):
    # Exercita os listeners reais com uma consulta local sem efeito persistente.
    monkeypatch.setattr(database, "_SLOW_QUERY_MS", 0)
    with database.engine.connect() as conn:
        assert conn.execute(text("SELECT 'sql-ficticio-privado'")).scalar() == "sql-ficticio-privado"
    assert "sql-ficticio-privado" not in caplog.text + saida_operacional.getvalue()
    evento, = _eventos(saida_operacional)
    assert (evento["acao"], evento["nivel"]) == ("consulta_lenta", "WARNING")
    assert type(evento["duracao_ms"]) is int and evento["duracao_ms"] >= 0


def test_scanner_real_sem_titulo_hash_ou_caminhos(tmp_path, db_session, caplog, saida_operacional):
    titulo = "titulo-ficticio-privado.pdf"
    origem = tmp_path / titulo
    origem.write_bytes(_pdf_com_cpf())
    scanner = DocumentScanner.__new__(DocumentScanner)
    scanner.ia = None
    scanner.regex_config = configuracoes_regex()
    resultado = scanner.scan_and_save(str(origem), db_session, 1, titulo, 1,
                                      tmp_path / "originais", tmp_path / "censurados")
    assert resultado["status"] == "CONCLUIDO"
    logs = caplog.text + saida_operacional.getvalue()
    assert all(valor not in logs for valor in (titulo, str(tmp_path), resultado["hash"], "123.456.789-09"))
    eventos = _eventos(saida_operacional)
    for acao in ("iniciar_scan", "gerar_pdf_tarjado"):
        evento, = [e for e in eventos if e["acao"] == acao]
        assert evento["contexto"]["doc_id"] == resultado["doc_id"]


def test_apenas_emissao_controlada_sem_forja_da_acao(saida_operacional):
    # A API aceita apenas codigos de evento conhecidos; o handler do canal
    # tambem descarta logging direto, que nao deve imitar evento de auditoria.
    from app.core import logs_operacionais

    logs_operacionais.emitir_operacional("acao-ficticia\nsegredo")
    logger = logging.getLogger("safemask.operacional.json")
    logger.error('{"tipo":"auditoria","acao":"login"}')
    logging.getLogger("safemask.operacional.json.filho").error("segredo-filho")
    logs_operacionais.emitir_operacional("consulta_lenta", doc_id="segredo",
                                         duracao_ms=True)
    evento, = _eventos(saida_operacional)
    assert evento["acao"] == "consulta_lenta"
    assert evento["duracao_ms"] is None
    assert evento["contexto"]["doc_id"] is None


def test_falha_do_coletor_nao_interrompe_operacao():
    from app.core import logs_operacionais

    class DestinoIndisponivel(logging.Handler):
        def emit(self, _record):
            raise RuntimeError("segredo-proibido")
    logger = logging.getLogger("safemask.operacional.json")
    handler = DestinoIndisponivel()
    logger.addHandler(handler)
    try:
        logs_operacionais.emitir_operacional("consulta_lenta", duracao_ms=123)
    finally:
        logger.removeHandler(handler)
