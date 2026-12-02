"""Execução ordenada das migrations idempotentes ao iniciar a API (#212).

Cada versão só é registrada após a etapa retornar com sucesso. As etapas
legadas usam suas próprias transações, por isso precisam ser idempotentes:
uma queda entre o commit do DDL e o registro da versão permite retomada.
"""
import re
import sqlite3
import threading
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine

_TRAVA_POSTGRES = 741020212
_TRAVA_MEMORIA = threading.RLock()
_VERSAO = re.compile(r"\d{3}_[a-z][a-z0-9_]*")


@contextmanager
def _trava(engine: Engine):
    if engine.dialect.name == "postgresql":
        with engine.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(:chave)"), {"chave": _TRAVA_POSTGRES})
            conn.commit()
            try:
                yield
            finally:
                try:
                    conn.execute(text("SELECT pg_advisory_unlock(:chave)"), {"chave": _TRAVA_POSTGRES})
                    conn.commit()
                except Exception:
                    # Nunca devolver ao pool uma sessão com lock pendente.
                    conn.invalidate()
                    raise
    elif engine.dialect.name == "sqlite":
        arquivo = engine.url.database
        if not arquivo or arquivo == ":memory:":
            with _TRAVA_MEMORIA:
                yield
        else:
            # Lock de processo por arquivo, separado do banco de dados que
            # as etapas abrem e gravam. Funciona também no Windows/SQLite.
            caminho = str(Path(arquivo).resolve()) + ".migrations-lock"
            conn = sqlite3.connect(caminho, timeout=60)
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield
            finally:
                conn.close()
    else:
        raise ValueError("Dialeto de migrations não suportado.")


def aplicar(
    engine: Engine,
    migrations: Sequence[tuple[str, Callable[[], None]]],
    *,
    preparar: Callable[[], None] | None = None,
    finalizar: Callable[[], None] | None = None,
) -> None:
    """Serializa inicializações, registra versões e retoma passos incompletos."""
    versoes = [versao for versao, _ in migrations]
    if (
        any(not _VERSAO.fullmatch(versao) for versao in versoes)
        or versoes != sorted(versoes)
        or len({v[:3] for v in versoes}) != len(versoes)
    ):
        raise ValueError("Migrations devem ter identificadores únicos em ordem crescente.")

    with _trava(engine):
        with engine.begin() as conn:
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "versao VARCHAR(100) PRIMARY KEY, "
                "aplicado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            ))
            aplicadas = set(conn.execute(text("SELECT versao FROM schema_migrations")).scalars())
        if not aplicadas.issubset(versoes):
            raise RuntimeError("Banco contém versão de schema desconhecida; verifique o rollback.")
        # Não aceitar histórico com lacunas que poderiam mudar a ordem do DDL.
        prefixo = set(versoes[:len(aplicadas)])
        if aplicadas != prefixo:
            raise RuntimeError("Histórico de migrations inconsistente.")
        if preparar:
            preparar()
        for versao, migrar in migrations:
            if versao in aplicadas:
                continue
            migrar()
            with engine.begin() as conn:
                conn.execute(text("INSERT INTO schema_migrations (versao) VALUES (:versao)"), {"versao": versao})
        if finalizar:
            finalizar()
