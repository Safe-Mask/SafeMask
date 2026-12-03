"""Canal JSON Lines dos eventos tecnicos proprios do SafeMask, esquema v1.

Somente eventos e resultados enumerados e metadados limitados. Nunca formatar
mensagens livres, argumentos de excecao, SQL, configuracoes ou entrada externa.
"""
import json
import logging
from datetime import UTC, datetime

from app.core.datas import iso_utc

# (acao, resultado) -> (nivel, motivo). Sem caminhos, nomes ou valores de
# configuracao. "sucesso" num evento de inicio descreve apenas essa etapa.
_EVENTOS = {
    ("configuracao_ativa", "sucesso"): ("INFO", None),
    ("configuracao_inteira_invalida", "erro"): ("WARNING", None),
    ("configuracao_cors_invalida", "erro"): ("ERROR", None),
    ("configuracao_descensura_invalida", "erro"): ("WARNING", None),
    ("configuracao_fila_invalida", "erro"): ("WARNING", None),
    ("configuracao_retencao_auditoria_invalida", "erro"): ("WARNING", None),
    ("retencao_auditoria_abaixo_minimo", "erro"): ("WARNING", None),
    ("expurgo_auditoria_desligado", "sucesso"): ("INFO", None),
    ("expurgar_auditoria", "sucesso"): ("INFO", None),
    ("expurgar_auditoria", "erro"): ("ERROR", "falha_processamento"),
    ("liberar_trava_armazenamento", "erro"): ("ERROR", "indisponibilidade"),
    ("remover_arquivo_retencao", "erro"): ("ERROR", "falha_processamento"),
    ("consulta_lenta", "sucesso"): ("WARNING", None),
    ("vincular_organizacao_legada", "sucesso"): ("INFO", None),
    ("enviar_email_recuperacao", "sucesso"): ("INFO", None),
    ("enviar_email_recuperacao", "erro"): ("ERROR", "indisponibilidade"),
    ("validar_pdf", "negado"): ("WARNING", "arquivo_invalido"),
    ("agendar_processamento", "erro"): ("ERROR", "indisponibilidade"),
    ("liberar_trava_documento", "erro"): ("ERROR", "indisponibilidade"),
    ("processar_documento", "erro"): ("ERROR", "falha_processamento"),
    ("analisar_documento", "erro"): ("ERROR", "falha_processamento"),
    ("processar_documento_lote", "erro"): ("ERROR", "falha_processamento"),
    ("integridade_ingestao", "negado"): ("WARNING", "integridade_invalida"),
    ("integridade_ingestao_lote", "negado"): ("WARNING", "integridade_invalida"),
    ("integridade_processamento_lote", "negado"): ("WARNING", "integridade_invalida"),
    ("limpar_saida_nao_referenciada", "erro"): ("ERROR", "falha_processamento"),
    ("descensura_sem_mascaras", "negado"): ("WARNING", "integridade_invalida"),
    ("modelo_ner_ausente", "erro"): ("WARNING", "arquivo_ausente"),
    ("iniciar_carregamento_ner", "sucesso"): ("INFO", None),
    ("carregar_modelo_ner", "sucesso"): ("INFO", None),
    ("carregar_modelo_ner", "erro"): ("ERROR", "indisponibilidade"),
    ("scanner_somente_regex", "sucesso"): ("WARNING", None),
    ("modelo_ner_sem_mapa", "erro"): ("WARNING", None),
    ("marcar_scan_erro", "erro"): ("ERROR", "falha_processamento"),
    ("iniciar_scan", "sucesso"): ("INFO", None),
    ("iniciar_ocr", "sucesso"): ("INFO", None),
    ("concluir_deteccao", "sucesso"): ("INFO", None),
    ("gerar_pdf_tarjado", "sucesso"): ("INFO", None),
    ("gerar_pdf_tarjado", "erro"): ("ERROR", "falha_processamento"),
    ("descartar_achado_invalido", "negado"): ("INFO", "arquivo_invalido"),
    ("descartar_mascara_invalida", "negado"): ("WARNING", "integridade_invalida"),
    ("gerar_pdf_parcial", "sucesso"): ("INFO", None),
}

_MARCADOR = object()


class _SaidaJSON(logging.StreamHandler):
    def handleError(self, record):
        # O destino pode falhar; nao imprimir o LogRecord nem traceback.
        pass


def _somente_evento_controlado(record: logging.LogRecord) -> bool:
    # Nao aceitar texto livre ou JSON de logging direto neste canal.
    return getattr(record, "_safemask_operacional", None) is _MARCADOR


logger = logging.getLogger("safemask.operacional.json")
if not logger.handlers:
    handler = _SaidaJSON()
    handler.setFormatter(logging.Formatter("%(message)s"))
    # O filtro do logger nao roda para registros propagados de descendentes.
    handler.addFilter(_somente_evento_controlado)
    logger.addHandler(handler)
logger.setLevel(logging.INFO)
logger.propagate = False
logger.addFilter(_somente_evento_controlado)


def emitir_operacional(acao: str, resultado: str = "sucesso", *,
                       doc_id: int | None = None, duracao_ms: int | None = None) -> None:
    """Emite evento controlado; nunca interfere no fluxo de quem o chama."""
    try:
        if type(acao) is not str or type(resultado) is not str:
            return
        metadados = _EVENTOS.get((acao, resultado))
        if metadados is None:
            return
        nivel, motivo = metadados
        evento = {
            "schema_version": 1,
            "data_hora": iso_utc(datetime.now(UTC)),
            "tipo": "operacional",
            "nivel": nivel,
            "acao": acao,
            "resultado": resultado,
            "contexto": {
                "log_id": None, "user_id": None,
                "doc_id": doc_id if type(doc_id) is int and doc_id > 0 else None,
                "team_id": None, "cargo_id": None, "alvo_user_id": None,
            },
            "motivo": motivo,
            "duracao_ms": duracao_ms if type(duracao_ms) is int and duracao_ms >= 0 else None,
        }
        logger.log(logging.getLevelName(nivel),
                   json.dumps(evento, ensure_ascii=False, separators=(",", ":")),
                   extra={"_safemask_operacional": _MARCADOR})
    except Exception:
        # Nao transformar problema no coletor em erro de upload, envio etc.
        pass
