"""Lixeira opt-in: continuidade dos arquivos, não prova de proveniência."""
import hashlib
import hmac
import os
import re
import stat
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import wraps
from inspect import iscoroutinefunction, signature

from fastapi import HTTPException
from sqlalchemy import func, inspect, text

from app.core import armazenamento
from app.core.audit import registrar
from app.core.logs_operacionais import emitir_operacional
from app.models.cargo import Cargo
from app.models.documentos import Documento
from app.models.equipe import Equipe
from app.models.usuario_equipe import UsuarioEquipe

VARIAVEL_DIAS = "SAFEMASK_RETENCAO_DOCUMENTOS_DIAS"
PROCESSANDO = ("AGUARDANDO", "PROCESSANDO")

class ConfiguracaoInvalida(ValueError):
    pass


def agora_utc():
    return datetime.now(UTC).replace(tzinfo=None)


def dias_retencao():
    """Ausente mantém comportamento anterior; valor inválido não apaga."""
    bruto = os.getenv(VARIAVEL_DIAS)
    if bruto is None:
        return None
    bruto = bruto.strip()
    try:
        dias = int(bruto)
        if not bruto.isascii() or not bruto.isdigit() or dias <= 0:
            raise ValueError
        agora_utc() + timedelta(days=dias)
        return dias
    except (ValueError, OverflowError):
        raise ConfiguracaoInvalida("Configure um prazo positivo de retenção em dias.") from None


# Ingestões e geração de cache: compartilhado. Exclusão física e transições de lixeira:
# exclusivo entre verificação de referências, commit e remoção física.
_LOCK_STORAGE = 743102144145
_mutex = threading.Lock()
_leitores = 0
_escritor = False


@contextmanager
def travar_armazenamento(db, *, exclusivo=False):
    global _leitores, _escritor
    bind = db.get_bind()
    if bind.dialect.name == "postgresql":
        sufixo = "" if exclusivo else "_shared"
        with bind.connect() as conn:
            args = {"chave": _LOCK_STORAGE}
            adquirido = bool(conn.execute(text(f"SELECT pg_try_advisory_lock{sufixo}(:chave)"), args).scalar())
            conn.commit()
            try:
                yield adquirido
            finally:
                if adquirido:
                    try:
                        conn.execute(text(f"SELECT pg_advisory_unlock{sufixo}(:chave)"), args)
                        conn.commit()
                    except Exception:
                        conn.invalidate()
                        emitir_operacional("liberar_trava_armazenamento", "erro")
        return
    # SQLite: somente processo único, conforme fila e migrações.
    with _mutex:
        adquirido = not _escritor and (not exclusivo or not _leitores)
        if adquirido:
            if exclusivo:
                _escritor = True
            else:
                _leitores += 1
    try:
        yield adquirido
    finally:
        if adquirido:
            with _mutex:
                if exclusivo:
                    _escritor = False
                else:
                    _leitores -= 1


def proteger_escrita(funcao):
    """Preserva assinatura FastAPI e chamadas diretas da semeadura."""
    sig = signature(funcao)

    def banco(args, kwargs):
        return sig.bind(*args, **kwargs).arguments["db"]

    def checar(adquirido):
        if not adquirido:
            raise HTTPException(409, "Armazenamento em manutenção; tente novamente.")

    if iscoroutinefunction(funcao):
        @wraps(funcao)
        async def async_wrapper(*args, **kwargs):
            with travar_armazenamento(banco(args, kwargs)) as adquirido:
                checar(adquirido)
                return await funcao(*args, **kwargs)
        return async_wrapper

    @wraps(funcao)
    def wrapper(*args, **kwargs):
        with travar_armazenamento(banco(args, kwargs)) as adquirido:
            checar(adquirido)
            return funcao(*args, **kwargs)
    return wrapper


def equipes_lideradas(db, operador):
    if not operador.organizacao_id:
        return set()
    return {i[0] for i in db.query(Equipe.team_id)
            .join(UsuarioEquipe, UsuarioEquipe.team_id == Equipe.team_id)
            .join(Cargo, Cargo.cargo_id == UsuarioEquipe.cargo_id)
            .filter(Equipe.organizacao_id == operador.organizacao_id,
                    UsuarioEquipe.user_id == operador.user_id, Cargo.nivel >= 3).all()}


def registrar_transacao(db, request, user_id, acao, **kwargs):
    """Se a auditoria falhar, a transição também não será confirmada."""
    evento = registrar(db, request, user_id, acao, commit=False, **kwargs)
    if evento is None or not inspect(evento).persistent:
        db.rollback()
        raise RuntimeError("Falha ao registrar auditoria.")


def _arquivos_do_hash(digest, originais, censurados):
    prefixo = re.escape(digest)
    formatos = (
        (originais, re.compile(rf"{prefixo}\.pdf", re.IGNORECASE)),
        (censurados, re.compile(
            rf"{prefixo}(?:_tarjado|_[0-9]+_[0-9a-f]{{32}}_tarjado|_parcial_nivel[1-4]_[0-9a-f_]+)?\.pdf",
            re.IGNORECASE)),
    )
    for pasta, padrao in formatos:
        if pasta.is_symlink() or not pasta.is_dir():
            raise OSError("Diretório de armazenamento indisponível.")
        if pasta.is_dir():
            for arquivo in pasta.iterdir():
                if padrao.fullmatch(arquivo.name):
                    yield arquivo


def apagar_sem_referencias(db, digest, originais, censurados):
    """Só sob trava exclusiva; mesmo inativos e outros tenants contam."""
    if not isinstance(digest, str) or not digest or not digest.isalnum():
        return 0, 1
    if db.query(Documento.doc_id).filter(func.lower(Documento.hash_documento) == digest.lower()).first():
        return 0, 0
    referenciados = {armazenamento.nome_do_arquivo(caminho).lower() for (caminho,) in
                    db.query(Documento.caminho_storage).all() if caminho}
    apagados = falhas = 0
    try:
        for arquivo in _arquivos_do_hash(digest, originais, censurados):
            if arquivo.parent == censurados and arquivo.name.lower() in referenciados:
                continue
            try:
                if not arquivo.is_file() or arquivo.is_symlink():
                    falhas += 1
                    continue
                arquivo.unlink()
                apagados += 1
            except OSError:
                falhas += 1
    except OSError:
        falhas += 1
    if falhas:
        emitir_operacional("remover_arquivo_retencao", "erro")
    return apagados, falhas


class ArquivoIndisponivel(Exception):
    pass


def _sha_valido(digest):
    return isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None


def _hash_arquivo(caminho):
    """Abre somente arquivo regular, sem seguir links; não altera os bytes."""
    try:
        if caminho.parent.is_symlink() or caminho.is_symlink() or not caminho.is_file():
            raise ArquivoIndisponivel()
        fd = os.open(caminho, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as arquivo:
            if not stat.S_ISREG(os.fstat(arquivo.fileno()).st_mode):
                raise ArquivoIndisponivel()
            return hashlib.file_digest(arquivo, "sha256").hexdigest()
    except OSError:
        raise ArquivoIndisponivel() from None


def _original_exato(documento, originais):
    digest = documento.hash_documento
    if not _sha_valido(digest):
        raise ArquivoIndisponivel()
    # A rota legada de original usa glob por prefixo. Não restaurar se
    # houver ambiguidade, inclusive arquivo extra/renomeado ou link.
    candidatos = list(originais.glob(f"{digest}*"))
    if (len(candidatos) != 1 or candidatos[0].stem != digest
            or candidatos[0].suffix.lower() != ".pdf"):
        raise ArquivoIndisponivel()
    if not hmac.compare_digest(_hash_arquivo(candidatos[0]), digest):
        raise ArquivoIndisponivel()


def _versao_exata(documento, censurados):
    digest = documento.hash_documento
    if not _sha_valido(digest):
        raise ArquivoIndisponivel()
    nome = armazenamento.nome_do_arquivo(documento.caminho_storage or "")
    # A versão publicada deve ser exatamente a que já estava no registro.
    # Nunca recorrer ao caminho absoluto externo nem ao fallback por prefixo.
    if re.fullmatch(rf"{digest}(?:_tarjado|_{documento.doc_id}_[0-9a-f]{{32}}_tarjado)?\.pdf", nome, re.IGNORECASE) is None:
        raise ArquivoIndisponivel()
    caminho = censurados / nome
    fingerprint = _hash_arquivo(caminho)
    esperado = documento.hash_censurado
    if esperado is not None and (not _sha_valido(esperado) or not hmac.compare_digest(fingerprint, esperado)):
        raise ArquivoIndisponivel()
    if caminho.stem.lower() == digest and not hmac.compare_digest(fingerprint, digest):
        raise ArquivoIndisponivel()
    return caminho, fingerprint


def fingerprint_arquivamento(documento, censurados):
    """Continuidade apenas: não atesta autenticidade da tarja histórica."""
    if documento.status_processamento != "CONCLUIDO":
        return None
    try:
        _, fingerprint = _versao_exata(documento, censurados)
        return fingerprint
    except ArquivoIndisponivel:
        # Pode ocultar bytes ausentes/irregulares; não reativá-los.
        return None


def verificar_restauracao(documento, originais, censurados):
    if documento.status_processamento == "CONCLUIDO":
        caminho, fingerprint = _versao_exata(documento, censurados)
        if not _sha_valido(documento.hash_versao_lixeira) or not hmac.compare_digest(fingerprint, documento.hash_versao_lixeira):
            raise ArquivoIndisponivel()
        # salvar-censurado histórico guarda hash.pdf; não há original.
        if caminho.stem.lower() == documento.hash_documento:
            return
    _original_exato(documento, originais)
