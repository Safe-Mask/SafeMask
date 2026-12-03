"""Inventário somente leitura de integridade, por líder e volume autorizado."""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path


class _Parser(argparse.ArgumentParser):
    def error(self, _message):
        # O parser padrão pode repetir um valor passado por engano (segredo).
        self.exit(2, "Argumentos de inventário inválidos. Consulte --help.\n")


def _engine_leitura(url):
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url

    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        # SQLite operado exclusivamente sobre cópia offline consistente:
        # immutable + mode=ro não cria ou altera banco/journal/SHM. Recusar
        # sidecars para não ignorar transações ainda não consolidadas.
        if parsed.query or not parsed.database:
            raise ValueError()
        caminho = Path(parsed.database)
        if (not caminho.is_absolute() or ".." in caminho.parts
                or caminho.resolve(strict=True) != caminho or not caminho.is_file()):
            raise ValueError()
        for sufixo in ("-wal", "-shm", "-journal"):
            sidecar = Path(str(caminho) + sufixo)
            if sidecar.exists() or sidecar.is_symlink():
                raise ValueError()
        uri = caminho.as_uri() + "?mode=ro&immutable=1"
        return create_engine("sqlite://", creator=lambda: sqlite3.connect(uri, uri=True),
                             hide_parameters=True)
    if parsed.get_backend_name() == "postgresql":
        # A transação de inventário é REPEATABLE READ READ ONLY. A conta
        # fornecida deve ter somente as permissões de leitura necessárias.
        return create_engine(parsed, hide_parameters=True)
    raise ValueError()


def main(argv=None):
    parser = _Parser(description=__doc__)
    parser.add_argument("--operador-id", required=True, type=int,
                        help="ID de líder autorizado; somente equipes que lidera.")
    parser.add_argument("--confirmar-pausa-escritas", required=True, action="store_true",
                        help="Confirmar backup consistente offline ou pausa de escritores.")
    args = parser.parse_args(argv)
    raiz = os.getenv("SAFEMASK_PASTA_UPLOADS", "").strip()
    url = os.getenv("DATABASE_URL", "").strip()
    if (not 1 <= args.operador_id <= 2147483647 or not raiz or not url
            or not Path(raiz).is_absolute()):
        print("Configuração de inventário incompleta.", file=sys.stderr)
        return 2
    engine = None
    try:
        # Nada importa app.main: não há boot da API, migrations, fila ou
        # tarefas. A URL/volume precisam ser explicitamente fornecidos.
        engine = _engine_leitura(url)
        from sqlalchemy.orm import Session

        from app.core.inventario_integridade import inventariar

        with Session(engine, autoflush=False) as db:
            relatorio = inventariar(db, args.operador_id, Path(raiz))
        print(json.dumps(relatorio, ensure_ascii=False, sort_keys=True))
        return int(relatorio["documentos_com_pendencia"] > 0)
    except Exception:
        # Nenhum detalhe de conexão, tabela, arquivo ou traceback é impresso.
        print("Inventário incompleto: revise configuração, escopo, pausa e disponibilidade.", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
