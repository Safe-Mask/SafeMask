"""Aprovação adicional opt-in. RBAC e tenant são sempre reavaliados."""
import hashlib
import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.core import autorizacao, fila
from app.core.audit import (
    ACAO_APROVAR_DESMASCARAMENTO,
    ACAO_RECUSAR_DESMASCARAMENTO,
    ACAO_REVOGAR_DESMASCARAMENTO,
    ACAO_SOLICITAR_DESMASCARAMENTO,
    ACAO_VER_ORIGINAL,
    ACAO_VER_PARCIAL,
    RESULTADO_NEGADO,
    registrar,
)
from app.core.datas import iso_utc
from app.models.cargo import Cargo
from app.models.dado_sensivel import DadoSensivel
from app.models.documentos import Documento
from app.models.equipe import Equipe
from app.models.solicitacao_desmascaramento import SolicitacaoDesmascaramento as Solicitacao
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe

FLAG = "SAFEMASK_EXIGIR_APROVACAO_DESMASCARAMENTO"
PRAZO_PEDIDO = timedelta(hours=24)
PRAZO_APROVACAO = timedelta(minutes=60)
ACOES = {
    "aprovar": ACAO_APROVAR_DESMASCARAMENTO,
    "recusar": ACAO_RECUSAR_DESMASCARAMENTO,
    "revogar": ACAO_REVOGAR_DESMASCARAMENTO,
}


def agora():
    return datetime.now(UTC).replace(tzinfo=None)


def exigida():
    valor = os.getenv(FLAG, "").strip().lower()
    if valor in ("", "false", "0"):
        return False
    if valor in ("true", "1"):
        return True
    # Nunca interpretar erro de configuração como dispensa de aprovação.
    raise HTTPException(503, "Política de aprovação indisponível.")


@dataclass(frozen=True)
class Contexto:
    documento: Documento
    team_id: int
    organizacao_id: int
    vinculo_id: int
    cargo_id: int
    nivel: int


def _vinculo(db, user_id, team_id, organizacao_id):
    return (db.query(UsuarioEquipe.user_team_id, UsuarioEquipe.cargo_id, Cargo.nivel)
            .join(Usuario, Usuario.user_id == UsuarioEquipe.user_id)
            .join(Equipe, Equipe.team_id == UsuarioEquipe.team_id)
            .join(Cargo, Cargo.cargo_id == UsuarioEquipe.cargo_id)
            .filter(UsuarioEquipe.user_id == user_id, UsuarioEquipe.team_id == team_id,
                    Usuario.organizacao_id == organizacao_id, Equipe.organizacao_id == organizacao_id)
            .first())


def contexto(db, usuario, doc_id):
    linha = (db.query(Documento, UsuarioEquipe.team_id, Equipe.organizacao_id)
             .join(UsuarioEquipe, UsuarioEquipe.user_team_id == Documento.user_team_id)
             .join(Equipe, Equipe.team_id == UsuarioEquipe.team_id)
             .join(Usuario, Usuario.user_id == UsuarioEquipe.user_id)
             .filter(Documento.doc_id == doc_id, Documento.ativo.is_(True),
                     Usuario.organizacao_id == Equipe.organizacao_id)
             .populate_existing().first())
    if linha is None or linha.organizacao_id is None:
        raise HTTPException(404, "Documento não encontrado ou sem acesso.")
    vinculo = _vinculo(db, usuario.user_id, linha.team_id, linha.organizacao_id)
    if vinculo is None:
        raise HTTPException(404, "Documento não encontrado ou sem acesso.")
    return Contexto(linha.Documento, linha.team_id, linha.organizacao_id, *vinculo)


def _permitida(doc, nivel, versao):
    if doc.status_processamento != "CONCLUIDO":
        return False
    minimo_original = autorizacao.nivel_min_original(doc.nivel_seguranca)
    if versao == "original":
        return nivel >= minimo_original
    if versao == "parcial":
        # /parcial de quem tem acesso ao integral entrega o ORIGINAL.
        return autorizacao.nivel_min_parcial(doc.nivel_seguranca) <= nivel < minimo_original
    return False


def _assinatura(db, doc, versao):
    dados = [
        doc.doc_id, doc.user_team_id, doc.hash_documento, doc.caminho_storage,
        getattr(doc, "hash_censurado", None), doc.nivel_seguranca,
        autorizacao.nivel_min_original(doc.nivel_seguranca),
        autorizacao.nivel_min_parcial(doc.nivel_seguranca),
    ]
    if versao == "parcial":
        # Tarjas e níveis gravados do documento determinam o conteúdo parcial.
        dados.extend([list(linha) for linha in (
            db.query(DadoSensivel.sensivel_id, DadoSensivel.pagina, DadoSensivel.coordenadas,
                     DadoSensivel.espaco_coordenadas, DadoSensivel.nivel_requerido)
            .filter(DadoSensivel.doc_id == doc.doc_id).order_by(DadoSensivel.sensivel_id).all())])
    return hashlib.sha256(json.dumps(dados, sort_keys=True).encode()).hexdigest()


def _solicitante_valido(db, s, ctx):
    if (s.doc_id != ctx.documento.doc_id or s.team_id != ctx.team_id
            or s.organizacao_id != ctx.organizacao_id):
        return False
    vinculo = _vinculo(db, s.solicitante_id, s.team_id, s.organizacao_id)
    return bool(
        vinculo is not None
        and tuple(vinculo) == (s.vinculo_solicitante_id, s.cargo_solicitante_id, s.nivel_solicitante)
        and _permitida(ctx.documento, vinculo.nivel, s.versao)
        and s.assinatura_documento == _assinatura(db, ctx.documento, s.versao)
    )


def _decisor_valido(db, s):
    if s.decisor_id is None or s.decisor_id == s.solicitante_id:
        return False
    vinculo = _vinculo(db, s.decisor_id, s.team_id, s.organizacao_id)
    return bool(vinculo is not None and vinculo.user_team_id == s.vinculo_decisor_id
                and vinculo.nivel >= autorizacao.NIVEL_LIDER)


def _vigente(db, s, ctx):
    return (s.slot_ativo == 1 and s.estado in ("pendente", "aprovada") and s.expira_em > agora()
            and _solicitante_valido(db, s, ctx)
            and (s.estado == "pendente" or _decisor_valido(db, s)))


def _resposta(s):
    estado = s.estado
    if estado in ("pendente", "aprovada") and s.expira_em <= agora():
        estado = "expirada"
    return {
        "solicitacao_id": s.solicitacao_id, "doc_id": s.doc_id, "versao": s.versao,
        "motivo": s.motivo, "estado": estado, "solicitante_id": s.solicitante_id,
        "decisor_id": s.decisor_id, "criado_em": iso_utc(s.criado_em),
        "decidido_em": iso_utc(s.decidido_em), "expira_em": iso_utc(s.expira_em),
    }


def _confirmar(db, request, usuario, ctx, s, acao):
    # A decisão jamais sobrevive à falha da auditoria.
    try:
        db.flush()
        evento = registrar(db, request, usuario.user_id, acao, commit=False,
                           documento=ctx.documento, team_id=ctx.team_id,
                           detalhe=f"{s.versao}:{s.solicitacao_id}")
        if evento is None:
            raise HTTPException(503, "Não foi possível registrar a operação.")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Já existe uma solicitação vigente.") from None
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, "Não foi possível registrar a operação.") from None
    except HTTPException:
        db.rollback()
        raise
    return _resposta(s)


def _negar(db, request, usuario, ctx, acao, mensagem="Operação não permitida."):
    registrar(db, request, usuario.user_id, acao, documento=ctx.documento,
              team_id=ctx.team_id, resultado=RESULTADO_NEGADO)
    raise HTTPException(403, mensagem)


def _pedidos(db, ctx):
    return db.query(Solicitacao).filter(
        Solicitacao.doc_id == ctx.documento.doc_id, Solicitacao.team_id == ctx.team_id,
        Solicitacao.organizacao_id == ctx.organizacao_id).populate_existing()


def criar(db, request, usuario, doc_id, versao, motivo):
    # Fora do escopo sempre 404, mesmo se o documento estiver ocupado.
    contexto(db, usuario, doc_id)
    with fila.travar_documento(db, doc_id) as livre:
        if not livre:
            raise HTTPException(409, "Documento ocupado. Tente novamente.")
        ctx = contexto(db, usuario, doc_id)
        if not _permitida(ctx.documento, ctx.nivel, versao):
            _negar(db, request, usuario, ctx, ACAO_SOLICITAR_DESMASCARAMENTO,
                   "A versão solicitada não está disponível para seu cargo.")
        anterior = (_pedidos(db, ctx).filter_by(solicitante_id=usuario.user_id, versao=versao,
                                              slot_ativo=1).first())
        if anterior is not None:
            if _vigente(db, anterior, ctx):
                raise HTTPException(409, "Já existe uma solicitação vigente.")
            anterior.estado = "expirada" if anterior.expira_em <= agora() else "revogada"
            anterior.slot_ativo = None
            db.flush()
        instante = agora()
        s = Solicitacao(doc_id=doc_id, team_id=ctx.team_id, organizacao_id=ctx.organizacao_id,
                        solicitante_id=usuario.user_id, vinculo_solicitante_id=ctx.vinculo_id,
                        cargo_solicitante_id=ctx.cargo_id, nivel_solicitante=ctx.nivel,
                        versao=versao, motivo=motivo, estado="pendente", slot_ativo=1,
                        assinatura_documento=_assinatura(db, ctx.documento, versao),
                        criado_em=instante, expira_em=instante + PRAZO_PEDIDO)
        db.add(s)
        return _confirmar(db, request, usuario, ctx, s, ACAO_SOLICITAR_DESMASCARAMENTO)


def listar(db, usuario, doc_id):
    ctx = contexto(db, usuario, doc_id)
    gate = exigida()
    lider = ctx.nivel >= autorizacao.NIVEL_LIDER
    versao = next(
        (v for v in ("original", "parcial") if _permitida(ctx.documento, ctx.nivel, v)), None,
    )
    query = _pedidos(db, ctx)
    if not lider:
        query = query.filter_by(solicitante_id=usuario.user_id)

    tem_pedido = tem_aprovacao = False
    itens = []
    for s in query.order_by(Solicitacao.solicitacao_id.desc()).all():
        item = _resposta(s)
        proprio = s.solicitante_id == usuario.user_id
        vigente = _vigente(db, s, ctx)
        if item["estado"] in ("pendente", "aprovada") and not vigente:
            item["estado"] = "invalidada"
        acoes = []
        if vigente:
            if lider and not proprio and s.estado == "pendente":
                acoes.extend(("aprovar", "recusar"))
            if lider or proprio:
                acoes.append("revogar")
            if proprio and s.versao == versao:
                tem_pedido = True
                tem_aprovacao = s.estado == "aprovada" or tem_aprovacao
        itens.append({**item, "proprio": proprio, "acoes_permitidas": acoes})
    # Indícios para a interface, não autorização: o pedido, a decisão e a
    # entrega de bytes ainda revalidam a matriz e os vínculos no servidor.
    return {
        "aprovacao_exigida": gate,
        "versao_permitida": versao,
        "pode_solicitar": versao is not None and not tem_pedido,
        "pode_baixar": versao is not None and (not gate or tem_aprovacao),
        "solicitacoes": itens,
    }


def decidir(db, request, usuario, doc_id, solicitacao_id, acao):
    contexto(db, usuario, doc_id)
    with fila.travar_documento(db, doc_id) as livre:
        if not livre:
            raise HTTPException(409, "Documento ocupado. Tente novamente.")
        ctx = contexto(db, usuario, doc_id)
        lider = ctx.nivel >= autorizacao.NIVEL_LIDER
        if acao != "revogar" and not lider:
            _negar(db, request, usuario, ctx, ACOES[acao])
        query = _pedidos(db, ctx).filter_by(solicitacao_id=solicitacao_id)
        if not lider:
            query = query.filter_by(solicitante_id=usuario.user_id)
        s = query.first()
        if s is None:
            raise HTTPException(404, "Solicitação não encontrada ou sem acesso.")
        if acao == "revogar":
            if s.slot_ativo != 1 or s.estado not in ("pendente", "aprovada"):
                raise HTTPException(409, "Solicitação não está vigente.")
            s.estado = "revogada"
            s.slot_ativo = None
        else:
            if s.solicitante_id == usuario.user_id:
                _negar(db, request, usuario, ctx, ACOES[acao], "Não é permitido decidir a própria solicitação.")
            if s.estado != "pendente" or not _vigente(db, s, ctx):
                raise HTTPException(409, "Solicitação não está vigente.")
            s.decisor_id, s.vinculo_decisor_id = usuario.user_id, ctx.vinculo_id
            s.decidido_em = agora()
            if acao == "aprovar":
                s.estado = "aprovada"
                s.expira_em = s.decidido_em + PRAZO_APROVACAO
            else:
                s.estado = "recusada"
                s.slot_ativo = None
        return _confirmar(db, request, usuario, ctx, s, ACOES[acao])


@contextmanager
def exigir(db, request, usuario, documento, versao, nivel_esperado):
    """Revalida a versão e mantém a trava até a resposta ser materializada."""
    if not exigida():
        yield
        return
    with fila.travar_documento(db, documento.doc_id) as livre:
        if not livre:
            raise HTTPException(409, "Documento ocupado. Tente novamente.")
        ctx = contexto(db, usuario, documento.doc_id)
        if ctx.nivel != nivel_esperado:
            raise HTTPException(409, "Cargo alterado. Consulte novamente o documento.")
        s = (_pedidos(db, ctx).filter_by(solicitante_id=usuario.user_id, versao=versao,
                                         estado="aprovada", slot_ativo=1).first())
        if s is None or not _vigente(db, s, ctx):
            acao = ACAO_VER_ORIGINAL if versao == "original" else ACAO_VER_PARCIAL
            _negar(db, request, usuario, ctx, acao, "Aprovação de desmascaramento vigente necessária.")
        yield


def revogar_documento(db, doc_id):
    """A lixeira não pode reativar uma aprovação antiga após restauração."""
    db.query(Solicitacao).filter_by(doc_id=doc_id, slot_ativo=1).update(
        {"estado": "revogada", "slot_ativo": None}, synchronize_session=False)


def revogar_vinculo(db, team_id, vinculo_id):
    """Promoção ou remoção posterior não reativa pedido ligado ao papel antigo."""
    db.query(Solicitacao).filter(
        Solicitacao.team_id == team_id, Solicitacao.slot_ativo == 1,
        or_(Solicitacao.vinculo_solicitante_id == vinculo_id,
            Solicitacao.vinculo_decisor_id == vinculo_id),
    ).update({"estado": "revogada", "slot_ativo": None}, synchronize_session=False)
