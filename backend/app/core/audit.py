"""Registro de trilha de auditoria.

O SRS (RN-010) exige que acesso e operacoes criticas fiquem registrados em
`log_auditoria`. A tabela existia, mas nenhuma rota gravava nela.
"""

import json
import logging
from datetime import UTC, datetime

from fastapi import Request
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.datas import iso_utc
from app.models.log_auditoria import LogAuditoria
from app.models.usuario_equipe import UsuarioEquipe


class _SaidaJSON(logging.StreamHandler):
    """Uma falha no destino nao deve imprimir excecoes ou parametros."""

    def handleError(self, record):
        pass


logger = logging.getLogger("safemask.audit.json")
if not logger.handlers:
    handler = _SaidaJSON()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)
# Nao passar pelo formatador geral nem emitir a linha duas vezes.
logger.propagate = False

# Acoes usadas nas rotas. Mantidas curtas porque `acao` tem String(100).
ACAO_LOGIN = "login"
ACAO_LOGIN_FALHO = "login_falha"
ACAO_LOGIN_BLOQUEADO = "login_bloqueado"
ACAO_LOGOUT = "logout"
ACAO_CADASTRO = "cadastro"
ACAO_RESET_SENHA_SOLICITACAO = "reset_senha_solicitacao"
ACAO_RESET_SENHA = "reset_senha"
ACAO_UPLOAD = "upload_documento"
ACAO_UPLOAD_LOTE = "upload_documento_lote"
ACAO_UPLOAD_CENSURADO = "upload_documento_censurado"
ACAO_LISTAR_DOCUMENTOS = "listar_documentos"
ACAO_VER_ORIGINAL = "ver_original"
ACAO_VER_PARCIAL = "ver_parcial"
ACAO_VER_CENSURADO = "ver_censurado"
ACAO_EXCLUIR_DOCUMENTO = "excluir_documento"
ACAO_RESTAURAR_DOCUMENTO = "restaurar_documento"
ACAO_INICIAR_EXPURGO_DOCUMENTO = "iniciar_expurgo_documento"
ACAO_EXPURGAR_DOCUMENTO = "expurgar_documento"
ACAO_CRIAR_EQUIPE = "criar_equipe"
ACAO_ATUALIZAR_EQUIPE = "atualizar_equipe"
ACAO_ADICIONAR_MEMBRO = "adicionar_membro"
ACAO_REMOVER_MEMBRO = "remover_membro"
ACAO_ALTERAR_CARGO = "alterar_cargo"
ACAO_ALTERAR_POLITICA_NIVEIS = "alterar_politica_niveis"
# Ajustes da revisao das tarjas no upload; o detalhe guarda so contagens.
ACAO_REVISAR_TARJAS = "revisar_tarjas"
# Comprovante de anonimizacao baixado (PI-III #217).
ACAO_GERAR_COMPROVANTE = "gerar_comprovante"
ACAO_CONVITE_EMPRESA = "convite_empresa"
ACAO_SOLICITAR_DESMASCARAMENTO = "solicitar_desmascaramento"
ACAO_APROVAR_DESMASCARAMENTO = "aprovar_desmascaramento"
ACAO_RECUSAR_DESMASCARAMENTO = "recusar_desmascaramento"
ACAO_REVOGAR_DESMASCARAMENTO = "revogar_desmascaramento"

# Resultado: "negado" e a recusa por permissao (cargo insuficiente, ou pessoa
# da mesma organizacao fora da equipe dona do documento). Uma trilha que so
# registra sucesso nao serve para investigar incidente.
# Acoes aceitas no filtro da consulta (GET /auditoria).
ACOES = frozenset(
    valor for nome, valor in list(globals().items()) if nome.startswith("ACAO_") and isinstance(valor, str)
)

RESULTADO_SUCESSO = "sucesso"
RESULTADO_NEGADO = "negado"
RESULTADO_ERRO = "erro"
_NIVEIS = {RESULTADO_SUCESSO: "INFO", RESULTADO_NEGADO: "WARNING", RESULTADO_ERRO: "ERROR"}
_PENDENTES = "safemask_eventos_auditoria_v1"


def _contexto_seguro(log_id=None, user_id=None, doc_id=None, team_id=None,
                     cargo_id=None, alvo_user_id=None) -> dict:
    campos = dict(log_id=log_id, user_id=user_id, doc_id=doc_id, team_id=team_id,
                  cargo_id=cargo_id, alvo_user_id=alvo_user_id)
    return {k: v if type(v) is int and v > 0 else None for k, v in campos.items()}


def _emitir(evento: dict) -> None:
    try:
        logger.log(logging.getLevelName(evento["nivel"]),
                   json.dumps(evento, ensure_ascii=False, separators=(",", ":")))
    except Exception:
        # Uma falha no coletor nao pode reverter uma operacao confirmada.
        pass


def _evento(acao: str, resultado: str, contexto: dict, *, tipo="auditoria",
            data_hora=None, motivo=None) -> dict:
    return {
        "schema_version": 1, "data_hora": iso_utc(data_hora or datetime.now(UTC)),
        "tipo": tipo, "nivel": _NIVEIS[resultado], "acao": acao, "resultado": resultado,
        "contexto": contexto, "motivo": motivo, "duracao_ms": None,
    }


def _motivo(acao, resultado, team_id, cargo_id, detalhe):
    # Apenas codigos controlados; nunca transportar o detalhe/IP da trilha.
    if acao == ACAO_LOGIN_FALHO:
        return "autenticacao_falhou"
    if acao == ACAO_LOGIN_BLOQUEADO:
        return "limite_tentativas"
    if resultado == RESULTADO_NEGADO:
        if isinstance(detalhe, str) and detalhe.startswith("integridade_"):
            return "integridade_invalida"
        if team_id is not None and cargo_id is None:
            return "fora_do_escopo"
    return None


def _falha_registro(contexto: dict) -> None:
    _emitir(_evento("registrar_auditoria", RESULTADO_ERRO, contexto, tipo="operacional",
                   motivo="falha_registrar_auditoria"))


@event.listens_for(Session, "after_commit")
def _apos_commit(db):
    pendentes = db.info.get(_PENDENTES, {})
    transacao = db.get_nested_transaction() or db.get_transaction()
    eventos = pendentes.pop(transacao, [])
    if transacao is not None and transacao.parent is not None:
        # Um SAVEPOINT confirmado ainda pode ser revertido pelo commit externo.
        pendentes.setdefault(transacao.parent, []).extend(eventos)
    else:
        for evento in eventos:
            _emitir(evento)


@event.listens_for(Session, "after_transaction_end")
def _apos_transacao(db, transacao):
    # Um rollback, close ou flush abortado descarta eventos nao confirmados.
    pendentes = db.info.get(_PENDENTES)
    if pendentes is not None:
        pendentes.pop(transacao, None)
        if not pendentes:
            db.info.pop(_PENDENTES, None)


def ip_do_cliente(request: Request | None) -> str:
    """IP de origem, respeitando X-Forwarded-For quando atras de proxy."""
    if request is None:
        return "desconhecido"

    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        # cadeia "cliente, proxy1, proxy2" - o primeiro e o cliente real.
        return forwarded.split(",")[0].strip()[:45]

    return (request.client.host if request.client else "desconhecido")[:45]


def _equipe_do_documento(db: Session, documento) -> int | None:
    vinculo = (
        db.query(UsuarioEquipe)
        .filter(UsuarioEquipe.user_team_id == documento.user_team_id)
        .first()
    )
    return vinculo.team_id if vinculo else None


def _cargo_na_equipe(db: Session, user_id: int, team_id: int) -> int | None:
    """Cargo de quem agiu na equipe; None se a pessoa nao pertence a ela."""
    vinculo = (
        db.query(UsuarioEquipe)
        .filter(UsuarioEquipe.user_id == user_id, UsuarioEquipe.team_id == team_id)
        .first()
    )
    return vinculo.cargo_id if vinculo else None


def registrar(
    db: Session,
    request: Request | None,
    user_id: int,
    acao: str,
    *,
    commit: bool = True,
    documento=None,
    team_id: int | None = None,
    cargo_id: int | None = None,
    alvo_user_id: int | None = None,
    resultado: str = RESULTADO_SUCESSO,
    detalhe: str | None = None,
) -> LogAuditoria | None:
    """Persiste a trilha e emite uma linha JSON somente depois do commit.

    IP e detalhe permanecem no banco; nao sao replicados no logger. Falhas
    do banco emitem apenas o codigo operacional, sem traceback ou parametros.
    Com commit=False o evento aguarda a confirmacao da transacao externa.
    """
    doc_id = None
    if (not isinstance(acao, str) or acao not in ACOES
            or not isinstance(resultado, str) or resultado not in _NIVEIS):
        _falha_registro(_contexto_seguro(user_id=user_id, team_id=team_id, cargo_id=cargo_id,
                                        alvo_user_id=alvo_user_id))
        return None
    if acao in {ACAO_LOGIN_FALHO, ACAO_LOGIN_BLOQUEADO}:
        resultado = RESULTADO_NEGADO
    try:
        if documento is not None:
            doc_id = documento.doc_id
            if team_id is None:
                team_id = _equipe_do_documento(db, documento)
        if cargo_id is None and team_id is not None:
            cargo_id = _cargo_na_equipe(db, user_id, team_id)
        entrada = LogAuditoria(
            user_id=user_id, acao=acao, ip_origem=ip_do_cliente(request),
            doc_id=doc_id, team_id=team_id, cargo_id=cargo_id, alvo_user_id=alvo_user_id,
            resultado=resultado, detalhe=detalhe[:200] if detalhe else None,
        )
        db.add(entrada)
        db.flush()
        contexto = _contexto_seguro(entrada.log_id, user_id, doc_id, team_id, cargo_id, alvo_user_id)
        evento = _evento(acao, resultado, contexto, data_hora=entrada.data_hora,
                         motivo=_motivo(acao, resultado, team_id, cargo_id, detalhe))
        transacao = db.get_nested_transaction() or db.get_transaction()
        db.info.setdefault(_PENDENTES, {}).setdefault(transacao, []).append(evento)
        if commit:
            db.commit()
        return entrada
    except Exception:
        try:
            db.rollback()
        except Exception:
            # Conexao indisponivel: nao propagar uma segunda excecao da auditoria.
            pass
        _falha_registro(_contexto_seguro(user_id=user_id, doc_id=doc_id, team_id=team_id,
                                        cargo_id=cargo_id, alvo_user_id=alvo_user_id))
        return None


def registrar_falha_login(db: Session, request: Request | None, user_id: int | None) -> None:
    """Tentativa de login sem usuario autenticavel usa user_id nulo ou -1.

    `log_auditoria.user_id` tem FK NOT NULL, entao tentativas anônimas entram
    com o menor id conhecido apenas para preservar o registro.
    """
    if user_id is None:
        return
    registrar(db, request, user_id, ACAO_LOGIN_FALHO)
