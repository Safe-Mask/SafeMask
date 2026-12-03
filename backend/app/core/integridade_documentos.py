"""Hash confiável de ingestão/derivação; snapshots privados para entrega."""
import hashlib
import hmac
import os
import re
import stat
import tempfile
from pathlib import Path, PureWindowsPath


class IntegridadeInvalida(Exception):
    def __init__(self, motivo):
        self.motivo = motivo
        super().__init__(motivo)


def sha_valido(valor):
    return isinstance(valor, str) and re.fullmatch(r"[0-9a-f]{64}", valor) is not None


def referencia_censurada(documento):
    """Hash gravado na geração, ou da ingestão para nome explícito hash.pdf.

    O endpoint histórico salvar-censurado preservava exatamente os bytes
    recebidos. Não inferir referência a partir de arquivo localizado por
    fallback nem promover versões tarjadas legadas.
    """
    if documento.hash_censurado is not None:
        return documento.hash_censurado
    digest = documento.hash_documento
    nome = PureWindowsPath(documento.caminho_storage or "").name
    if sha_valido(digest) and nome.lower() == f"{digest}.pdf":
        return digest
    return None


def estrita():
    # Valor desconhecido nunca desativa silenciosamente a proteção.
    return os.getenv("SAFEMASK_INTEGRIDADE_ESTRITA", "false").strip().lower() != "false"


def digest_bytes(conteudo):
    return hashlib.sha256(conteudo).hexdigest()


def _copiar_hash(caminho, destino=None):
    """Não seguir links ou abrir pipes/dispositivos; hash dos bytes copiados."""
    try:
        if caminho.parent.is_symlink() or caminho.is_symlink():
            raise IntegridadeInvalida("arquivo_irregular")
        fd = os.open(caminho, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as origem:
            st = os.fstat(origem.fileno())
            identidade = caminho.lstat()
            if (not stat.S_ISREG(st.st_mode) or not stat.S_ISREG(identidade.st_mode)
                    or (st.st_dev, st.st_ino) != (identidade.st_dev, identidade.st_ino)):
                raise IntegridadeInvalida("arquivo_irregular")
            digest = hashlib.sha256()
            for bloco in iter(lambda: origem.read(1024 * 1024), b""):
                digest.update(bloco)
                if destino is not None:
                    destino.write(bloco)
            return digest.hexdigest()
    except FileNotFoundError:
        raise IntegridadeInvalida("arquivo_ausente") from None
    except OSError:
        raise IntegridadeInvalida("arquivo_indisponivel") from None


def exigir_hash(caminho, esperado):
    if not sha_valido(esperado):
        raise IntegridadeInvalida("referencia_invalida")
    if not hmac.compare_digest(_copiar_hash(caminho), esperado):
        raise IntegridadeInvalida("hash_divergente")


class Snapshot:
    """Pasta privada, não compartilhada com armazenamento ou cache legado.

    O arquivo que foi efetivamente copiado/verificado é o mesmo que vai para
    o scanner ou FileResponse, mesmo se o caminho de origem mudar depois.
    """
    def __init__(self, caminho, esperado=None):
        try:
            self.pasta = tempfile.TemporaryDirectory(prefix="safemask-integridade-")
        except OSError:
            raise IntegridadeInvalida("snapshot_indisponivel") from None
        self.caminho = Path(self.pasta.name) / "snapshot.pdf"
        try:
            with self.caminho.open("xb") as arquivo:
                self.digest = _copiar_hash(caminho, arquivo)
            if esperado is not None:
                if not sha_valido(esperado):
                    raise IntegridadeInvalida("referencia_invalida")
                if not hmac.compare_digest(self.digest, esperado):
                    raise IntegridadeInvalida("hash_divergente")
        except OSError:
            self.fechar()
            raise IntegridadeInvalida("snapshot_indisponivel") from None
        except Exception:
            self.fechar()
            raise

    def fechar(self):
        self.pasta.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.fechar()


def original_exato(documento, originais):
    digest = documento.hash_documento
    if not sha_valido(digest):
        raise IntegridadeInvalida("referencia_invalida")
    try:
        # Não usar glob/prefixo de hash: outros nomes não são originais.
        candidatos = [p for p in originais.iterdir() if p.name.lower() == f"{digest}.pdf"]
    except OSError:
        raise IntegridadeInvalida("arquivo_indisponivel") from None
    if not candidatos:
        raise IntegridadeInvalida("arquivo_ausente")
    # Ambiguidade (extensões legadas .PDF/.pdf) é permitida apenas se a
    # escolha determinística confere com o hash esperado.
    return sorted(candidatos, key=lambda p: (p.name != f"{digest}.pdf", p.name))[0]


def snapshot_original(documento, originais):
    return Snapshot(original_exato(documento, originais), documento.hash_documento)


def gravar_sem_sobrescrever(caminho, conteudo, digest):
    """Publicação atômica de conteúdo endereçado por hash, nunca reparar bytes
    antigos implicitamente. O link é atômico e falha se o destino existir.
    """
    if caminho.parent.is_symlink():
        raise IntegridadeInvalida("arquivo_irregular")
    with tempfile.TemporaryDirectory(prefix=".ingestao-", dir=caminho.parent) as pasta:
        origem = Path(pasta) / "ingestao.pdf"
        origem.write_bytes(conteudo)
        try:
            os.link(origem, caminho)
        except FileExistsError:
            exigir_hash(caminho, digest)
        except OSError:
            raise IntegridadeInvalida("arquivo_indisponivel") from None


def instalar_tarjado(doc, origem, staging, censurados, *, esperado=None):
    """Saída nova do scanner, não há leitura de uma versão antiga.

    Cópia validada com nome exclusivo (uma por Documento); metadata e
    digest da versão são gravados juntos na transação do chamador.
    """
    from uuid import uuid4

    if (not sha_valido(doc.hash_documento) or not origem.is_absolute()
            or origem.parent.resolve() != staging.resolve()):
        raise IntegridadeInvalida("arquivo_irregular")
    with Snapshot(origem, esperado) as snapshot:
        destino = censurados / f"{doc.hash_documento}_{doc.doc_id}_{uuid4().hex}_tarjado.pdf"
        # O snapshot pode estar em outro filesystem. Copiar ao mesmo volume
        # e publicar por hard link sem substituir outro arquivo.
        with tempfile.TemporaryDirectory(prefix=".tarjado-", dir=censurados) as pasta:
            temporario = Path(pasta) / "tarjado.pdf"
            with temporario.open("xb") as arquivo:
                digest = _copiar_hash(snapshot.caminho, arquivo)
            if not hmac.compare_digest(digest, snapshot.digest):
                raise IntegridadeInvalida("hash_divergente")
            os.link(temporario, destino)
    doc.hash_censurado = digest
    doc.caminho_storage = str(destino)
    return destino


def gravar_original(caminho, conteudo, digest):
    # Respeitar extensão legada em maiúsculas. Não criar uma segunda
    # versão canônica para ocultar corrupção preexistente.
    try:
        candidatos = [p for p in caminho.parent.iterdir() if p.name.lower() == f"{digest}.pdf"]
        for candidato in candidatos:
            exigir_hash(candidato, digest)
        if candidatos:
            return
        gravar_sem_sobrescrever(caminho, conteudo, digest)
    except OSError:
        raise IntegridadeInvalida("arquivo_indisponivel") from None
