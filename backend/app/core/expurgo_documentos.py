"""Expurgo opt-in da lixeira, com retry durável no próprio registro inativo."""
import os
import re
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func

from app.core import armazenamento, fila
from app.core import retencao_documentos as retencao
from app.core.audit import ACAO_EXPURGAR_DOCUMENTO, ACAO_INICIAR_EXPURGO_DOCUMENTO
from app.models.documentos import Documento
from app.models.log_auditoria import LogAuditoria
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe

VAR_EXECUTAR = "SAFEMASK_EXPURGO_DOCUMENTOS"
LIMITE_PADRAO = 100
LIMITE_MAXIMO = 1000
TERMINAIS = ("CONCLUIDO", "ERRO")


def _validar_politica(executar):
    if retencao.dias_retencao() is None:
        raise retencao.ConfiguracaoInvalida("Retenção de documentos desativada.")
    if executar and os.getenv(VAR_EXECUTAR, "").strip().lower() != "true":
        raise retencao.ConfiguracaoInvalida("Expurgo não habilitado explicitamente.")


def _instante_utc(agora):
    if agora is None:
        agora = datetime.now(UTC)
    if agora.tzinfo is None or agora.utcoffset() is None:
        raise ValueError("Instante precisa incluir fuso horário.")
    return agora.astimezone(UTC).replace(tzinfo=None)


def _elegivel(doc, instante):
    return (
        doc is not None and not doc.ativo
        and doc.excluido_em is not None and doc.expurgo_em is not None
        and doc.excluido_em < doc.expurgo_em <= instante
        and doc.status_processamento in TERMINAIS
    )


def _validar_pastas(originais, censurados):
    if (originais.name != "originais" or censurados.name != "censurados"
            or originais.parent.resolve() != censurados.parent.resolve()
            or any(p.is_symlink() or not p.is_dir() for p in (originais, censurados))):
        raise retencao.ConfiguracaoInvalida("Armazenamento indisponível.")


def _nome_valido(digest, nome):
    # Arquivos legados e saídas únicas de lote, sem glob baseado em DB.
    return re.fullmatch(
        rf"{digest}(?:_tarjado|_[0-9]+_[0-9a-f]{{32}}_tarjado)?\.pdf",
        nome, re.IGNORECASE,
    ) is not None


def _validar_referencia(doc, censurados):
    digest = doc.hash_documento
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return False
    if doc.caminho_storage:
        nome = armazenamento.nome_do_arquivo(doc.caminho_storage)
        if not _nome_valido(digest, nome):
            return False
        caminho_antigo = Path(doc.caminho_storage)
        # Uma instalação antiga podia manter o arquivo fora da pasta
        # configurada. Não seguir nem prometer remover esse caminho.
        try:
            if caminho_antigo.parent.resolve() != censurados.resolve():
                try:
                    caminho_antigo.lstat()
                except FileNotFoundError:
                    pass  # Caminho legado que já foi migrado.
                else:
                    return False
        except (OSError, RuntimeError):
            return False
    return True


def _artefatos_sem_outras_referencias(db, doc, originais, censurados):
    """Sob trava exclusiva de storage; todas as cópias contam, até inativas."""
    digest = doc.hash_documento
    outros = db.query(Documento).filter(Documento.doc_id != doc.doc_id)
    if outros.with_entities(Documento.doc_id).filter(
        func.lower(Documento.hash_documento) == digest.lower()
    ).first() is not None:
        return [], True
    # Preserva eventual referência legada a caminho compartilhado mesmo se
    # o hash de outro registro estiver inconsistente.
    referenciados = {
        armazenamento.nome_do_arquivo(caminho).lower()
        for (caminho,) in outros.with_entities(Documento.caminho_storage).all()
        if caminho
    }
    caminhos = list(retencao._arquivos_do_hash(digest, originais, censurados))
    preservados = [
        p for p in caminhos if p.parent == censurados and p.name.lower() in referenciados
    ]
    return [p for p in caminhos if p not in preservados], bool(preservados)


def _verificar_artefatos(db, doc, originais, censurados):
    """Não interpretar um volume vazio como expurgo bem-sucedido inicial."""
    if not _validar_referencia(doc, censurados):
        return None
    caminhos, compartilhado = _artefatos_sem_outras_referencias(db, doc, originais, censurados)
    if not caminhos and not compartilhado:
        # Só um início durável anterior permite repetir uma limpeza que
        # tenha removido todos os bytes antes de falhar no commit final.
        iniciado = db.query(LogAuditoria.log_id).filter_by(
            doc_id=doc.doc_id, acao=ACAO_INICIAR_EXPURGO_DOCUMENTO, resultado="sucesso"
        ).first()
        if iniciado is None:
            return None
    return caminhos, compartilhado


def _remover(caminhos):
    """Ausência anterior é idempotente; symlink/dispositivo nunca é removido."""
    apagados = falhas = 0
    for caminho in caminhos:
        try:
            if caminho.is_symlink():
                falhas += 1
                continue
            if not caminho.exists():
                continue
            if not caminho.is_file():
                falhas += 1
                continue
            caminho.unlink()
            apagados += 1
        except FileNotFoundError:
            pass
        except OSError:
            falhas += 1
    return apagados, falhas


def _registrar_falha(db, operador_id, doc, team_id, *, detalhe):
    # O registro continua inativo para retry. A falha de auditoria também
    # é contabilizada; nenhum resultado anuncia expurgo concluído.
    evento = retencao.registrar(
        db, None, operador_id, ACAO_EXPURGAR_DOCUMENTO, documento=doc,
        team_id=team_id, resultado="erro", detalhe=detalhe,
    )
    return evento is not None


def _executar_item(db, operador_id, doc_id, instante, originais, censurados, relatorio):
    with fila.travar_documento(db, doc_id) as doc_livre:
        if not doc_livre:
            relatorio["ocupados"] += 1
            return
        with retencao.travar_armazenamento(db, exclusivo=True) as storage_livre:
            if not storage_livre:
                relatorio["ocupados"] += 1
                return
            # Reavaliar a configuração, prazo, processamento, cargo e escopo
            # no momento de executar, não confiar na seleção da simulação.
            _validar_politica(True)
            _validar_pastas(originais, censurados)
            doc = db.get(Documento, doc_id, populate_existing=True)
            if not _elegivel(doc, instante):
                relatorio["ignorados"] += 1
                db.rollback()
                return
            operador = db.get(Usuario, operador_id, populate_existing=True)
            vinculo = db.get(UsuarioEquipe, doc.user_team_id, populate_existing=True)
            if (operador is None or vinculo is None
                    or vinculo.team_id not in retencao.equipes_lideradas(db, operador)):
                relatorio["ignorados"] += 1
                db.rollback()
                return
            team_id = vinculo.team_id
            artefatos = _verificar_artefatos(db, doc, originais, censurados)
            if artefatos is None:
                relatorio["invalidos"] += 1
                if not _registrar_falha(db, operador_id, doc, team_id, detalhe="referencia_invalida_ou_ausente"):
                    relatorio["falhas"] += 1
                return

            # Antes de remover qualquer byte, registrar a decisão. A linha
            # permanece na lixeira, vencida e não restaurável, se algo falhar.
            retencao.registrar_transacao(db, None, operador_id, ACAO_INICIAR_EXPURGO_DOCUMENTO,
                                         documento=doc, team_id=team_id, detalhe=f"registro:{doc_id}")
            db.commit()
            caminhos, compartilhado = _artefatos_sem_outras_referencias(db, doc, originais, censurados)
            apagados, falhas = _remover(caminhos)
            relatorio["arquivos_apagados"] += apagados
            relatorio["falhas_arquivos"] += falhas
            if falhas:
                # Retry idempotente: os bytes já removidos não precisam voltar.
                if not _registrar_falha(db, operador_id, doc, team_id, detalhe="remocao_incompleta"):
                    relatorio["falhas"] += 1
                return

            # Só remover metadados/achados quando o disco estiver resolvido
            # ou as demais referências justificarem preservação dos bytes.
            # A auditoria final é atômica com a exclusão do registro.
            db.query(LogAuditoria).filter_by(doc_id=doc_id).update(
                {LogAuditoria.doc_id: None}, synchronize_session=False
            )
            detalhe = f"registro:{doc_id};" + ("compartilhado" if compartilhado else "concluido")
            retencao.registrar_transacao(db, None, operador_id, ACAO_EXPURGAR_DOCUMENTO,
                                         team_id=team_id, detalhe=detalhe)
            db.delete(doc)
            db.commit()
            relatorio["documentos_excluidos"] += 1
            if compartilhado:
                relatorio["compartilhados"] += 1


def expurgar_vencidos(db, operador, *, originais: Path, censurados: Path, executar=False,
                      agora=None, limite=LIMITE_PADRAO):
    """Só executa política explícita; simulação não altera banco nem disco."""
    _validar_politica(executar)
    if type(limite) is not int or not 1 <= limite <= LIMITE_MAXIMO:
        raise ValueError("Limite inválido.")
    instante = _instante_utc(agora)
    equipes = retencao.equipes_lideradas(db, operador)
    consulta = (
        db.query(Documento.doc_id)
        .join(UsuarioEquipe, UsuarioEquipe.user_team_id == Documento.user_team_id)
        .filter(UsuarioEquipe.team_id.in_(equipes), Documento.ativo.is_(False),
                Documento.excluido_em.is_not(None), Documento.expurgo_em <= instante,
                Documento.excluido_em < Documento.expurgo_em,
                Documento.status_processamento.in_(TERMINAIS))
    )
    total = consulta.count()
    ids = [i[0] for i in consulta.order_by(Documento.expurgo_em, Documento.doc_id).limit(limite).all()]
    relatorio = {"modo": "execucao" if executar else "simulacao", "elegiveis": total,
                 "selecionados": len(ids), "documentos_excluidos": 0, "arquivos_apagados": 0,
                 "compartilhados": 0, "falhas_arquivos": 0, "ocupados": 0, "invalidos": 0,
                 "ignorados": 0, "falhas": 0}
    _validar_pastas(originais, censurados)
    if not executar:
        # Apenas inspeção: sem log de início, sem unlink e sem commit.
        # Referências/arquivos podem mudar após a simulação; a execução
        # sempre repete a validação sob as travas.
        for doc_id in ids:
            doc = db.get(Documento, doc_id, populate_existing=True)
            try:
                if not _elegivel(doc, instante):
                    relatorio["ignorados"] += 1
                elif _verificar_artefatos(db, doc, originais, censurados) is None:
                    relatorio["invalidos"] += 1
            except OSError:
                relatorio["falhas_arquivos"] += 1
        return relatorio
    operador_id = operador.user_id
    db.rollback()
    for doc_id in ids:
        try:
            _executar_item(db, operador_id, doc_id, instante, originais, censurados, relatorio)
        except retencao.ConfiguracaoInvalida:
            db.rollback()
            raise
        except Exception:
            # Sem parâmetros, caminhos, conteúdo ou traceback. Uma falha
            # depois da remoção de bytes não elimina o registro vencido.
            db.rollback()
            relatorio["falhas"] += 1
        finally:
            db.rollback()
    return relatorio
