"""Gerenciador do watch da pasta base em tempo de execucao.

O servico nasce lendo `service.yaml`, mas o admin precisa escolher a pasta no
client sem reiniciar o processo. Este modulo concentra o estado do watch
(thread, pasta atual, ultimo ciclo e falhas) para que a rota de configuracao
possa parar e subir a ingestao de forma segura.

O gerenciador e um singleton por processo (`obter_gerenciador`). Ele usa o
mesmo `SessionLocal` do servico, por isso a rota responde com o estado real do
watch e nao com uma copia da configuracao.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.core import fila, ingestao_pasta, service_config
from app.core.datas import iso_utc
from app.database import SessionLocal

logger = logging.getLogger(__name__)


class ErroConfiguracao(RuntimeError):
    """Pasta base invalida ou watch sem condicoes de iniciar."""


@dataclass
class StatusWatch:
    pasta_base: str | None = None
    ativo: bool = False
    intervalo_watch: int = service_config.INTERVALO_WATCH_PADRAO
    equipe_padrao: str = service_config.EQUIPE_PADRAO_PADRAO
    ultimo_ciclo_em: datetime | None = None
    documentos_ultimo_ciclo: int = 0
    documentos_ingeridos: int = 0
    ultima_falha: str | None = None
    motivo: str | None = None

    def para_dict(self) -> dict:
        return {
            "pasta_base": self.pasta_base,
            "watch_ativo": self.ativo,
            "intervalo_watch": self.intervalo_watch,
            "equipe_padrao": self.equipe_padrao,
            "ultimo_ciclo_em": iso_utc(self.ultimo_ciclo_em),
            "documentos_ultimo_ciclo": self.documentos_ultimo_ciclo,
            "documentos_ingeridos": self.documentos_ingeridos,
            "ultima_falha": self.ultima_falha,
            "motivo": self.motivo,
        }


class GerenciadorWatch:
    """Dono do ciclo de vida do watch, reconfiguravel em runtime."""

    def __init__(self, config: service_config.ConfigService, sessionmaker=SessionLocal):
        self._config = config
        self._sessionmaker = sessionmaker
        self._watch: ingestao_pasta.ServicoWatch | None = None
        self._ingestor: ingestao_pasta.IngestorPasta | None = None
        self._trava = threading.RLock()
        self._status = StatusWatch(
            pasta_base=str(config.pasta_base) if config.pasta_base else None,
            intervalo_watch=config.intervalo_watch,
            equipe_padrao=config.equipe_padrao,
        )

    @property
    def config(self) -> service_config.ConfigService:
        return self._config

    def iniciar(self) -> dict:
        with self._trava:
            if self._watch is None:
                self._subir()
            return self._status.para_dict()

    def reconfigurar(self, pasta_base: str | Path, *, persistir: bool = True) -> dict:
        """Valida, persiste e sobe o watch apontando para a nova pasta.

        A persistencia acontece antes de parar o watch atual: se o yaml estiver
        ilegivel, o servico continua ingerindo a pasta antiga em vez de ficar
        sem nenhuma.
        """
        caminho = Path(pasta_base).expanduser()
        if not caminho.is_dir():
            raise ErroConfiguracao(f"Pasta nao encontrada ou nao e um diretorio: {caminho}")
        caminho = caminho.resolve()

        if persistir:
            service_config.salvar_pasta_base(caminho)

        with self._trava:
            self._parar()
            self._config.pasta_base = caminho
            self._status.pasta_base = str(caminho)
            self._subir()
        return self._status.para_dict()

    def escanear_agora(self) -> int:
        """Roda um ciclo imediato; devolve quantos documentos foram criados."""
        with self._trava:
            ingestor = self._ingestor
            if ingestor is None:
                raise ErroConfiguracao(
                    self._status.motivo or "Pasta base nao configurada."
                )
            db = self._sessionmaker()
            try:
                criados = ingestor.ciclo(db)
            finally:
                db.close()
            self._registrar_ciclo(criados)
            return criados

    def parar(self) -> None:
        with self._trava:
            self._parar()

    def status(self) -> dict:
        with self._trava:
            return self._status.para_dict()

    # --- interno ----------------------------------------------------------

    def _subir(self) -> None:
        self._status.intervalo_watch = self._config.intervalo_watch
        self._status.equipe_padrao = self._config.equipe_padrao

        pasta = self._config.pasta_base
        if pasta is None:
            self._inativo("Pasta base nao configurada.")
            return

        pasta = Path(pasta).expanduser()
        if not pasta.is_dir():
            self._inativo(f"Pasta nao encontrada: {pasta}")
            return

        db = self._sessionmaker()
        try:
            vinculo, motivo = ingestao_pasta.resolver_vinculo_ingestao(
                db, self._config.equipe_padrao
            )
        finally:
            db.close()

        if vinculo is None:
            self._inativo(f"Nao ha usuario para receber a ingestao: {motivo}")
            return

        def agendar_scan(doc_id: int) -> None:
            from app.routes.documentos import processar_upload_da_fila

            fila.agendar(processar_upload_da_fila, doc_id)

        self._ingestor = ingestao_pasta.IngestorPasta(
            pasta, vinculo, agendar=agendar_scan
        )
        self._watch = ingestao_pasta.ServicoWatch(
            self._ingestor,
            self._sessionmaker,
            self._config.intervalo_watch,
            ao_ciclo=self._registrar_ciclo,
            ao_falha=self._registrar_falha,
        )
        self._watch.iniciar()

        self._status.pasta_base = str(pasta)
        self._status.ativo = True
        self._status.motivo = None
        logger.info("Watch reconfigurado para %s", pasta)

    def _parar(self) -> None:
        watch = self._watch
        self._watch = None
        self._ingestor = None
        self._status.ativo = False
        if watch is not None:
            watch.parar()
        self._status.motivo = "Watch parado."

    def _inativo(self, motivo: str) -> None:
        self._status.ativo = False
        self._status.motivo = motivo
        logger.warning("Watch nao iniciado: %s", motivo)

    def _registrar_ciclo(self, criados: int) -> None:
        # Callback roda na thread do watch, enquanto `parar()` pode estar
        # segurando a trava. Nao adquirir a trava aqui evita deadlock no join.
        self._status.ultimo_ciclo_em = datetime.now(UTC)
        self._status.documentos_ultimo_ciclo = criados
        self._status.documentos_ingeridos += criados
        self._status.ultima_falha = None

    def _registrar_falha(self, mensagem: str) -> None:
        self._status.ultima_falha = mensagem


_gerenciador: GerenciadorWatch | None = None


def obter_gerenciador(
    config: service_config.ConfigService | None = None,
) -> GerenciadorWatch:
    """Singleton criado no boot; a rota usa a mesma instancia do `main.py`."""
    global _gerenciador
    if _gerenciador is None:
        _gerenciador = GerenciadorWatch(config or service_config.carregar())
    return _gerenciador


def definir_gerenciador(gerenciador: GerenciadorWatch | None) -> None:
    """Troca o singleton (testes) e restaura o estado entre casos."""
    global _gerenciador
    _gerenciador = gerenciador
