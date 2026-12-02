import logging
import os
import time

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

logger = logging.getLogger("safemask.slow_query")

load_dotenv()

# SQLite e o padrao do servico on-premise: arquivo local, zero dependencia
# para a TI da empresa (veja estrutura_logica.md). DATABASE_URL comecando em
# postgres:// ainda e aceita para quem preferir PostgreSQL.
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./safemask.db")

# Neon normalmente fornece postgresql://...; garantimos driver psycopg2 explicito.
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

_ENGINE_KWARGS: dict = {}
if not DATABASE_URL.startswith("sqlite"):
    _ENGINE_KWARGS["pool_pre_ping"] = True

engine = create_engine(DATABASE_URL, echo=False, **_ENGINE_KWARGS)

# `dado_sensivel.coordenadas` usa `postgresql.JSONB`. Com o SQLite default do
# servico on-premise, registramos um compilador que emite `JSON` onde JSONB
# nao existe (Postgres continua usando o JSONB nativo).
from sqlalchemy.dialects.postgresql import JSONB  # noqa: E402
from sqlalchemy.ext.compiler import compiles  # noqa: E402


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kwargs):  # noqa: ANN001, ANN003, ANN202
    return "JSON"

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

_SLOW_QUERY_MS = int(os.getenv("SLOW_QUERY_MS", "100"))

if _SLOW_QUERY_MS > 0:
    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):
        conn.info.setdefault("_qstart", []).append(time.monotonic())

    @event.listens_for(engine, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):
        elapsed_ms = (time.monotonic() - conn.info["_qstart"].pop()) * 1000
        if elapsed_ms >= _SLOW_QUERY_MS:
            logger.warning("SLOW QUERY %.0fms | %s", elapsed_ms, statement[:300])

Base = declarative_base()

# Importa todos os models para que fiquem registrados em Base.metadata antes
# de create_all(). Precisa ficar depois de `Base = declarative_base()`.
from app.models import *  # noqa: E402,F403
from app.models.organizacao import Organizacao  # noqa: E402


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def criar_tabelas():
    Base.metadata.create_all(bind=engine)


def garantir_indices():
    indices = [
        "CREATE INDEX IF NOT EXISTS idx_documentos_user_team_id ON documentos(user_team_id)",
        "CREATE INDEX IF NOT EXISTS idx_documentos_criado_em ON documentos(criado_em DESC)",
        "CREATE INDEX IF NOT EXISTS idx_dado_sensivel_doc_id ON dado_sensivel(doc_id)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_equipe_team_id ON usuario_equipe(team_id)",
        "CREATE INDEX IF NOT EXISTS idx_log_auditoria_user_id ON log_auditoria(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_equipe_organizacao_id ON equipe(organizacao_id)",
        "CREATE INDEX IF NOT EXISTS idx_usuario_organizacao_id ON usuario(organizacao_id)",
    ]
    with engine.begin() as conn:
        for ddl in indices:
            conn.execute(text(ddl))


# Colunas de contexto da trilha de auditoria. create_all nao altera tabela que
# ja existe, entao um banco criado antes delas as recebe por ALTER TABLE.
_COLUNAS_AUDITORIA = {
    "doc_id": "INTEGER REFERENCES documentos(doc_id) ON DELETE SET NULL",
    "team_id": "INTEGER REFERENCES equipe(team_id) ON DELETE SET NULL",
    "cargo_id": "INTEGER REFERENCES cargo(cargo_id) ON DELETE SET NULL",
    "alvo_user_id": "INTEGER REFERENCES usuario(user_id) ON DELETE SET NULL",
    "resultado": "VARCHAR(20) NOT NULL DEFAULT 'sucesso'",
    "detalhe": "VARCHAR(200)",
}


def garantir_schema_auditoria(bind=None):
    """Acrescenta a `log_auditoria` as colunas de contexto que faltarem e os
    indices da consulta (por equipe, documento e data).

    Os indices ficam aqui, e nao em garantir_indices(), porque dependem das
    colunas novas. Idempotente. `bind` existe para o teste.
    """
    bind = bind if bind is not None else engine
    inspector = inspect(bind)
    if "log_auditoria" not in inspector.get_table_names():
        return

    existentes = {coluna["name"] for coluna in inspector.get_columns("log_auditoria")}
    faltantes = [(nome, ddl) for nome, ddl in _COLUNAS_AUDITORIA.items() if nome not in existentes]

    with bind.begin() as conn:
        for nome, ddl in faltantes:
            if bind.dialect.name == "postgresql":
                conn.execute(text(f"ALTER TABLE log_auditoria ADD COLUMN IF NOT EXISTS {nome} {ddl}"))
            elif bind.dialect.name == "sqlite":
                conn.execute(text(f"ALTER TABLE log_auditoria ADD COLUMN {nome} {ddl}"))
        for ddl in (
            "CREATE INDEX IF NOT EXISTS idx_log_auditoria_team_id ON log_auditoria(team_id)",
            "CREATE INDEX IF NOT EXISTS idx_log_auditoria_doc_id ON log_auditoria(doc_id)",
            "CREATE INDEX IF NOT EXISTS idx_log_auditoria_data_hora ON log_auditoria(data_hora DESC)",
        ):
            conn.execute(text(ddl))


def garantir_schema_equipes():
    inspector = inspect(engine)
    if "equipe" not in inspector.get_table_names():
        return

    colunas = {coluna["name"] for coluna in inspector.get_columns("equipe")}
    if "descricao" in colunas:
        return

    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(text("ALTER TABLE equipe ADD COLUMN IF NOT EXISTS descricao TEXT"))
        elif engine.dialect.name == "sqlite":
            conn.execute(text("ALTER TABLE equipe ADD COLUMN descricao TEXT"))


def garantir_schema_documentos():
    inspector = inspect(engine)
    if "documentos" not in inspector.get_table_names():
        return

    colunas = {coluna["name"] for coluna in inspector.get_columns("documentos")}
    if "cpf_censurados" in colunas:
        return

    with engine.begin() as conn:
        if engine.dialect.name == "postgresql":
            conn.execute(
                text(
                    "ALTER TABLE documentos "
                    "ADD COLUMN IF NOT EXISTS cpf_censurados INTEGER NOT NULL DEFAULT 0"
                )
            )
        elif engine.dialect.name == "sqlite":
            conn.execute(
                text(
                    "ALTER TABLE documentos "
                    "ADD COLUMN cpf_censurados INTEGER NOT NULL DEFAULT 0"
                )
            )


def garantir_schema_documentos_origem():
    """Acrescenta `origem`/`enviado_por_user_id` e preenche os antigos.

    Documentos que vieram do watch da pasta tem uma linha de auditoria com
    `detalhe` iniciando em `watch_`; os demais nasceram de upload. O backfill
    roda uma vez por boot e e idempotente (so toca linhas ainda sem origem
    confiavel).
    """
    inspector = inspect(engine)
    if "documentos" not in inspector.get_table_names():
        return

    colunas = {coluna["name"] for coluna in inspector.get_columns("documentos")}
    with engine.begin() as conn:
        if "origem" not in colunas:
            sql = (
                "ALTER TABLE documentos ADD COLUMN IF NOT EXISTS "
                "origem VARCHAR(20) NOT NULL DEFAULT 'upload'"
            )
            if engine.dialect.name == "sqlite":
                sql = sql.replace("IF NOT EXISTS ", "")
            conn.execute(text(sql))
        if "enviado_por_user_id" not in colunas:
            sql = (
                "ALTER TABLE documentos ADD COLUMN IF NOT EXISTS "
                "enviado_por_user_id INTEGER REFERENCES usuario(user_id) ON DELETE SET NULL"
            )
            if engine.dialect.name == "sqlite":
                sql = sql.replace("IF NOT EXISTS ", "")
            conn.execute(text(sql))

    _backfill_origem_documentos()


def _backfill_origem_documentos() -> None:
    inspector = inspect(engine)
    tabelas = set(inspector.get_table_names())
    if "log_auditoria" not in tabelas:
        return

    with engine.begin() as conn:
        # `watch_` identifica a ingestao automatica da pasta base.
        conn.execute(
            text(
                "UPDATE documentos SET origem = 'pasta' "
                "WHERE origem = 'upload' AND doc_id IN ("
                "  SELECT doc_id FROM log_auditoria "
                "  WHERE doc_id IS NOT NULL AND detalhe LIKE 'watch!_%' ESCAPE '!'"
                ")"
            )
        )
        conn.execute(
            text(
                "UPDATE documentos SET enviado_por_user_id = ("
                "  SELECT l.user_id FROM log_auditoria l "
                "  WHERE l.doc_id = documentos.doc_id "
                "    AND l.acao = 'upload_documento' "
                "    AND (l.detalhe IS NULL OR l.detalhe NOT LIKE 'watch!_%' ESCAPE '!') "
                "  ORDER BY l.log_id ASC LIMIT 1"
                ") "
                "WHERE enviado_por_user_id IS NULL AND origem = 'upload'"
            )
        )


def recalcular_niveis_documentos(bind=None):
    """Sobe o nivel de protecao pelo maior nivel exigido dos dados detectados.

    Nunca diminui: um documento enviado como N4 continua N4 mesmo que o scan
    so encontre dados de nivel 2. Documentos da pasta nascem N1 e sobem
    conforme o conteudo. Idempotente.
    """
    bind = bind if bind is not None else engine
    tabelas = set(inspect(bind).get_table_names())
    if not {"documentos", "dado_sensivel"} <= tabelas:
        return

    with bind.begin() as conn:
        conn.execute(
            text(
                "UPDATE documentos SET nivel_seguranca = ("
                "  SELECT MAX(d.nivel_requerido) FROM dado_sensivel d "
                "  WHERE d.doc_id = documentos.doc_id"
                ") "
                "WHERE status_processamento = 'CONCLUIDO' AND ("
                "  SELECT MAX(d.nivel_requerido) FROM dado_sensivel d "
                "  WHERE d.doc_id = documentos.doc_id"
                ") > nivel_seguranca"
            )
        )


def _ddl_adicionar_organizacao(dialecto: str) -> dict[str, str]:
    """DDL de `ALTER TABLE` por tabela, ajustado ao dialeto.

    Postgres aceita `ADD COLUMN IF NOT EXISTS`, o que torna a migracao
    segura para rodar em paralelo. SQLite (usado nos testes) nao aceita e
    falha a sentenca; la o filtro de colunas ja garante que nao repetimos.
    """
    ddl = {
        "usuario": "ALTER TABLE usuario ADD COLUMN IF NOT EXISTS organizacao_id INTEGER",
        "equipe": "ALTER TABLE equipe ADD COLUMN IF NOT EXISTS organizacao_id INTEGER",
    }
    if dialecto == "sqlite":
        return {tabela: sql.replace("IF NOT EXISTS ", "") for tabela, sql in ddl.items()}
    return ddl


def _ddl_adicionar_coluna_espaco(dialecto: str) -> str:
    """DDL da coluna que diz em que espaco estao as coordenadas.

    Coluna nova com `DEFAULT 'pdf'` e `NOT NULL`: as linhas que ja existem
    materialmente cidram em `pdf`, que era o unico espaco que o scanner usava
    antes dela existir. Sem o default, o `ALTER TABLE` falharia em banco com
    dado.
    """
    sql = (
        "ALTER TABLE dado_sensivel ADD COLUMN IF NOT EXISTS "
        "espaco_coordenadas VARCHAR(10) NOT NULL DEFAULT 'pdf'"
    )
    if dialecto == "sqlite":
        return sql.replace("IF NOT EXISTS ", "")
    return sql


def corrigir_extensao_documentos(bind=None):
    """Grava a extensao sem ponto nos documentos antigos.

    O documento principal do upload ficava com a extensao vazia (o upload so
    aceita PDF) e o download a montava sem ponto. Idempotente:
    sem registro afetado, nada muda. `bind` existe para o teste.
    """
    bind = bind if bind is not None else engine
    if "documentos" not in inspect(bind).get_table_names():
        return
    with bind.begin() as conn:
        conn.execute(text("UPDATE documentos SET extensao = 'pdf' WHERE extensao = ''"))
        conn.execute(
            text("UPDATE documentos SET extensao = LOWER(SUBSTR(extensao, 2)) WHERE extensao LIKE '.%'")
        )


def garantir_schema_organizacoes():
    """Garante a organizacao unica e alinha bancos ja existentes.

    1 instalacao = 1 empresa (`estrutura_logica.md`): tudo vive em organizacao
    unica. A tabela e as colunas `organizacao_id` ficam porque o schema ja as
    tem e o filtro continua nas rotas (defesa em profundidade); aqui so
    acrescentamos o que faltar e juntamos linhas orfas na unica organizacao.
    """
    inspector = inspect(engine)
    tabelas = set(inspector.get_table_names())

    # `criar_telas()` normalmente ja criou a tabela no boot, mas criar aqui
    # deixa a migracao autocontida e executavel isoladamente.
    Organizacao.__table__.create(bind=engine, checkfirst=True)
    tabelas.add("organizacao")

    alteracoes = _ddl_adicionar_organizacao(engine.dialect.name)

    pendentes = {}
    for tabela, ddl in alteracoes.items():
        if tabela not in tabelas:
            continue
        colunas = {coluna["name"] for coluna in inspector.get_columns(tabela)}
        if "organizacao_id" in colunas:
            continue
        pendentes[tabela] = ddl

    with engine.begin() as conn:
        for ddl in pendentes.values():
            conn.execute(text(ddl))

    # As colunas novas vem antes do backfill: ele consulta `Usuario` pelo
    # modelo, e o modelo ja seleciona `token_version`. Sem a coluna, o proprio
    # backfill quebra com "no such column".
    _garantir_espaco_coordenadas(inspector, tabelas)
    _garantir_token_version(inspector, tabelas)
    garantir_coluna_usuario_precisa_trocar_senha(inspector, tabelas)

    _preencher_organizacoes_pendentes()


def _garantir_espaco_coordenadas(inspector, tabelas: set):
    """Acrescenta `dado_sensivel.espaco_coordenadas` em bancos existentes."""
    if "dado_sensivel" not in tabelas:
        return
    colunas = {c["name"] for c in inspector.get_columns("dado_sensivel")}
    if "espaco_coordenadas" in colunas:
        return
    with engine.begin() as conn:
        conn.execute(text(_ddl_adicionar_coluna_espaco(engine.dialect.name)))


def _garantir_token_version(inspector, tabelas: set):
    """Acrescenta `usuario.token_version` em bancos existentes.

    Coluna NOT NULL DEFAULT 0: todo usuario ja existente vale versao 0, que e
    exatamente o valor dos tokens de acesso ja emitidos. Sem o default o
    `ALTER TABLE` quebraria com dado em tabela.
    """
    if "usuario" not in tabelas:
        return
    colunas = {c["name"] for c in inspector.get_columns("usuario")}
    if "token_version" in colunas:
        return
    sql = (
        "ALTER TABLE usuario ADD COLUMN IF NOT EXISTS "
        "token_version INTEGER NOT NULL DEFAULT 0"
    )
    if engine.dialect.name == "sqlite":
        sql = sql.replace("IF NOT EXISTS ", "")
    with engine.begin() as conn:
        conn.execute(text(sql))


def garantir_coluna_usuario_precisa_trocar_senha(inspector, tabelas: set):
    """Acrescenta `usuario.precisa_trocar_senha` em bancos existentes.

    O admin semeadado no 1o boot responde 403 fora de /auth enquanto nao
    trocar a senha inicial. Usuarios ja existentes nascem com `false`, que e
    exatamente o comportamento de antes da coluna existir.
    """
    if "usuario" not in tabelas:
        return
    colunas = {c["name"] for c in inspector.get_columns("usuario")}
    if "precisa_trocar_senha" in colunas:
        return
    sql = (
        "ALTER TABLE usuario ADD COLUMN IF NOT EXISTS "
        "precisa_trocar_senha BOOLEAN NOT NULL DEFAULT FALSE"
    )
    if engine.dialect.name == "sqlite":
        # SQLite nao aceita o default booleano do Postgres; 0/1 equivalente.
        sql = "ALTER TABLE usuario ADD COLUMN precisa_trocar_senha INTEGER NOT NULL DEFAULT 0"
    with engine.begin() as conn:
        conn.execute(text(sql))


def _preencher_organizacoes_pendentes():
    """Backfill das linhas sem organizacao, uma vez, em qualquer boot."""
    # Import local: `app.core.tenancy` importa os models, que importam este
    # modulo. Dentro da funcao o `app.database` ja esta carregado.
    from app.core.tenancy import ORGANIZACAO_UNICA_NOME
    from app.models.equipe import Equipe
    from app.models.organizacao import Organizacao
    from app.models.usuario import Usuario

    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        pendentes = (
            db.query(Usuario).filter(Usuario.organizacao_id.is_(None)).count()
            + db.query(Equipe).filter(Equipe.organizacao_id.is_(None)).count()
        )
        if pendentes == 0:
            return

        unica = (
            db.query(Organizacao)
            .filter(Organizacao.nome == ORGANIZACAO_UNICA_NOME)
            .order_by(Organizacao.organizacao_id)
            .first()
        )
        if not unica:
            unica = Organizacao(nome=ORGANIZACAO_UNICA_NOME)
            db.add(unica)
            db.flush()

        atualizadas = (
            db.query(Usuario)
            .filter(Usuario.organizacao_id.is_(None))
            .update(
                {Usuario.organizacao_id: unica.organizacao_id},
                synchronize_session=False,
            )
        )
        atualizadas += (
            db.query(Equipe)
            .filter(Equipe.organizacao_id.is_(None))
            .update(
                {Equipe.organizacao_id: unica.organizacao_id},
                synchronize_session=False,
            )
        )
        db.commit()
        logger.info(
            "Organizacao unica '%s' ativada; %s registros vinculados.",
            ORGANIZACAO_UNICA_NOME,
            atualizadas,
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    criar_tabelas()
