"""Inventário de integridade somente leitura, sem promoção de referências legadas."""
import hashlib
import hmac
import os
import re
import stat
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import exists, select, text

from app.core import armazenamento, retencao_documentos
from app.core.audit import ACAO_UPLOAD_CENSURADO
from app.core.integridade_documentos import referencia_censurada, sha_valido
from app.models.documentos import Documento
from app.models.equipe import Equipe
from app.models.log_auditoria import LogAuditoria
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe


class InventarioIndisponivel(Exception):
    """A inspeção não pode fornecer um resultado completo e confiável."""


_ESTADOS = (
    "verificado", "legado_sem_referencia", "referencia_invalida", "ausente",
    "divergente", "irregular", "instavel", "ambiguo", "indisponivel", "nao_previsto",
)
_ESTADOS_OK = {"verificado", "nao_previsto"}
_EM_PROCESSAMENTO = {"AGUARDANDO", "PROCESSANDO"}
_STATUS_VALIDOS = _EM_PROCESSAMENTO | {"CONCLUIDO", "ERRO"}


def _contadores():
    return dict.fromkeys(_ESTADOS, 0)


def _flags_diretorio():
    # Não simular O_NOFOLLOW em plataformas que não oferecem a garantia.
    if (not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY")
            or not hasattr(os, "O_NOATIME") or os.open not in os.supports_dir_fd):
        raise InventarioIndisponivel()
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _abrir_sem_atime(nome, flags, *, dir_fd):
    # Ler bytes/diretórios sem tocar atime em volumes graváveis. A alternativa
    # só é permitida depois de confirmar que o próprio descritor é read-only.
    try:
        return os.open(nome, flags | os.O_NOATIME, dir_fd=dir_fd)
    except PermissionError:
        fd = os.open(nome, flags, dir_fd=dir_fd)
        try:
            if os.fstatvfs(fd).f_flag & os.ST_RDONLY:
                return fd
        except OSError:
            pass
        os.close(fd)
        raise


@contextmanager
def _diretorios(raiz: Path):
    """Abre a árvore por descritores, sem resolver ou seguir nenhum symlink."""
    if not raiz.is_absolute() or ".." in raiz.parts or raiz.anchor != "/":
        raise InventarioIndisponivel()
    flags = _flags_diretorio()
    pai = None
    filhos = []
    try:
        pai = os.open("/", flags)
        for parte in raiz.parts[1:]:
            novo = os.open(parte, flags, dir_fd=pai)
            os.close(pai)
            pai = novo
        for nome in ("originais", "censurados"):
            filhos.append(_abrir_sem_atime(nome, flags, dir_fd=pai))
        yield tuple(filhos)
    except (OSError, ValueError):
        raise InventarioIndisponivel() from None
    finally:
        for fd in filhos:
            os.close(fd)
        if pai is not None:
            os.close(pai)


def _identidade(st):
    return st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _identidade_diretorios(fds):
    return tuple(_identidade(os.fstat(fd)) for fd in fds)


def _inspecionar(dir_fd, nome, esperado):
    """Um artefato regular exato. Para legado sem referência, só stat.

    A identidade, tamanho e timestamps conferidos antes/depois evitam tratar
    alteração concorrente como verificação. Não há snapshot gravado em disco.
    """
    fd = None
    try:
        antes = os.stat(nome, dir_fd=dir_fd, follow_symlinks=False)
        if not stat.S_ISREG(antes.st_mode):
            return "irregular"
        if esperado is None:
            return "legado_sem_referencia"
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = _abrir_sem_atime(nome, flags, dir_fd=dir_fd)
        aberto = os.fstat(fd)
        if not stat.S_ISREG(aberto.st_mode) or _identidade(aberto) != _identidade(antes):
            return "instavel"
        digest = hashlib.sha256()
        for bloco in iter(lambda: os.read(fd, 1024 * 1024), b""):
            digest.update(bloco)
        depois = os.fstat(fd)
        atual = os.stat(nome, dir_fd=dir_fd, follow_symlinks=False)
        if _identidade(aberto) != _identidade(depois) or _identidade(aberto) != _identidade(atual):
            return "instavel"
        return "verificado" if hmac.compare_digest(digest.hexdigest(), esperado) else "divergente"
    except FileNotFoundError:
        return "instavel" if fd is not None else "ausente"
    except (OSError, ValueError):
        return "indisponivel"
    finally:
        if fd is not None:
            os.close(fd)


def _nomes_originais(fd):
    nomes = defaultdict(list)
    for nome in os.listdir(fd):
        canonico = nome.lower()
        if re.fullmatch(r"[0-9a-f]{64}\.pdf", canonico):
            nomes[canonico].append(nome)
    return nomes


def _nome_censurado(doc):
    """A referência pode ter caminho antigo, mas só usamos basename permitido.

    Não há fallback para outra revisão, caminho externo, cache parcial, link
    ou nome único de outro documento.
    """
    if not sha_valido(doc.hash_documento) or not doc.caminho_storage:
        return None
    nome = armazenamento.nome_do_arquivo(doc.caminho_storage)
    if re.fullmatch(
        rf"{doc.hash_documento}(?:_tarjado|_{doc.doc_id}_[0-9a-f]{{32}}_tarjado)?\.pdf",
        nome, re.IGNORECASE,
    ) is None:
        return None
    return nome


def _original(doc, fd, nomes, manual):
    digest = doc.hash_documento
    if not sha_valido(digest):
        return "referencia_invalida"
    if manual:
        return "nao_previsto"
    candidatos = nomes.get(f"{digest}.pdf", [])
    if not candidatos:
        return "ausente"
    if len(candidatos) != 1:
        return "ambiguo"
    return _inspecionar(fd, candidatos[0], digest)


def _censurado(doc, fd, nome):
    if doc.status_processamento in _EM_PROCESSAMENTO | {"ERRO"}:
        # Saída ausente durante o processamento/falha é esperada, mas
        # referência de saída incompatível com esse estado merece revisão.
        return "nao_previsto" if not doc.caminho_storage and doc.hash_censurado is None else "referencia_invalida"
    if doc.status_processamento != "CONCLUIDO" or nome is None:
        return "referencia_invalida"
    esperado = referencia_censurada(doc)
    if esperado is not None and not sha_valido(esperado):
        return "referencia_invalida"
    return _inspecionar(fd, nome, esperado)


@contextmanager
def _snapshot_db(db):
    """Somente transação de leitura. Não chamar com sessão de escrita."""
    if db.in_transaction() or db.new or db.dirty or db.deleted:
        raise InventarioIndisponivel()
    dialeto = db.get_bind().dialect.name
    anterior = None
    conn = None
    try:
        if dialeto == "postgresql":
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        elif dialeto == "sqlite":
            conn = db.connection()
            anterior = conn.exec_driver_sql("PRAGMA query_only").scalar_one()
            conn.exec_driver_sql("PRAGMA query_only = ON")
            conn.exec_driver_sql("BEGIN")
        else:
            raise InventarioIndisponivel()
        with db.no_autoflush:
            yield
    finally:
        try:
            if anterior is not None:
                conn.exec_driver_sql("PRAGMA query_only = ON" if anterior else "PRAGMA query_only = OFF")
        finally:
            db.rollback()


def inventariar(db, operador_id, raiz: Path):
    """Contagens por registro no escopo de equipes lideradas; nenhum detalhe."""
    # Trava exclusiva de storage compartilhada com uploads e retenção.
    # Não espera: serviço ocupado deve ser tratado como resultado incompleto.
    with retencao_documentos.travar_armazenamento(db, exclusivo=True) as livre:
        if not livre:
            raise InventarioIndisponivel()
        with _snapshot_db(db):
            operador = db.get(Usuario, operador_id)
            equipes = retencao_documentos.equipes_lideradas(db, operador) if operador is not None else set()
            if not equipes:
                raise InventarioIndisponivel()
            return _contar(db, equipes, operador.organizacao_id, raiz)


def _contar(db, equipes, organizacao_id, raiz):
    relatorio = {
        "modo": "somente_leitura", "resultado": "concluido",
        "documentos": {
            "total": 0, "ativos": 0, "inativos": 0, "concluidos": 0,
            "referencia_censurada_ausente": 0, "referencia_censurada_registrada": 0,
            "referencia_censurada_invalida": 0, "legados_concluidos": 0,
        },
        "originais": _contadores(), "censurados": _contadores(),
        "ativos_concluidos_pendentes": 0, "documentos_com_pendencia": 0,
        "processamento_pendente": 0, "processamento_erro": 0, "estado_invalido": 0,
    }
    # Carregar somente as colunas necessárias (sem título, conteúdo ou PII).
    manual_auditoria = exists().where(
        LogAuditoria.doc_id == Documento.doc_id,
        LogAuditoria.acao == ACAO_UPLOAD_CENSURADO,
        LogAuditoria.resultado == "sucesso",
    ).label("upload_so_censurado")
    consulta = (
        select(Documento.doc_id, Documento.ativo, Documento.status_processamento,
               Documento.hash_documento, Documento.hash_censurado, Documento.caminho_storage,
               manual_auditoria)
        .join(UsuarioEquipe, UsuarioEquipe.user_team_id == Documento.user_team_id)
        .join(Equipe, Equipe.team_id == UsuarioEquipe.team_id)
        .join(Usuario, Usuario.user_id == UsuarioEquipe.user_id)
        .where(UsuarioEquipe.team_id.in_(equipes), Equipe.organizacao_id == organizacao_id,
               Usuario.organizacao_id == organizacao_id)
        .order_by(Documento.doc_id)
        .execution_options(yield_per=100)
    )
    with _diretorios(raiz) as fds:
        originais, censurados = fds
        identidade = _identidade_diretorios(fds)
        nomes = _nomes_originais(originais)
        for doc in db.execute(consulta):
            cont = relatorio["documentos"]
            cont["total"] += 1
            cont["ativos" if doc.ativo else "inativos"] += 1
            concluido = doc.status_processamento == "CONCLUIDO"
            cont["concluidos"] += int(concluido)
            if doc.hash_censurado is None:
                cont["referencia_censurada_ausente"] += 1
                cont["legados_concluidos"] += int(concluido)
            elif sha_valido(doc.hash_censurado):
                cont["referencia_censurada_registrada"] += 1
            else:
                cont["referencia_censurada_invalida"] += 1
            nome = _nome_censurado(doc)
            # /salvar-censurado não cria segundo original. Em legado só
            # aceitar essa classificação se houver também o evento histórico.
            manual = bool(
                nome and nome.lower() == f"{doc.hash_documento}.pdf"
                and (doc.upload_so_censurado or doc.hash_censurado == doc.hash_documento)
            )
            origem = _original(doc, originais, nomes, manual)
            tarja = _censurado(doc, censurados, nome)
            relatorio["originais"][origem] += 1
            relatorio["censurados"][tarja] += 1
            pendente = origem not in _ESTADOS_OK or tarja not in _ESTADOS_OK or not concluido
            relatorio["documentos_com_pendencia"] += int(pendente)
            relatorio["ativos_concluidos_pendentes"] += int(doc.ativo and concluido and pendente)
            relatorio["processamento_pendente"] += int(doc.status_processamento in _EM_PROCESSAMENTO)
            relatorio["processamento_erro"] += int(doc.status_processamento == "ERRO")
            relatorio["estado_invalido"] += int(doc.status_processamento not in _STATUS_VALIDOS)
        # Se o volume mudou mesmo sob a pausa/trava, não anunciar relatório
        # concluído sobre um diretório que já não é o configurado.
        with _diretorios(raiz) as atuais:
            if _identidade_diretorios(fds) != identidade or _identidade_diretorios(atuais) != identidade:
                raise InventarioIndisponivel()
    return relatorio
