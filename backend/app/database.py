import os
import time

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

from app.core.logs_operacionais import emitir_operacional

load_dotenv()

# DATABASE_URL = (
#    f"postgresql+psycopg2://"
#    f"{os.getenv('DB_USER')}:{os.getenv('DB_PASSWORD')}"
#    f"@{os.getenv('DB_HOST')}:{os.getenv('DB_PORT')}"
#    f"/{os.getenv('DB_NAME')}"
#)

DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise ValueError("DATABASE_URL nao configurada no arquivo .env")

# Neon normalmente fornece postgresql://...; garantimos driver psycopg2 explicito.
if DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

engine = create_engine(DATABASE_URL, pool_pre_ping=True, echo=False)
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
            emitir_operacional("consulta_lenta", duracao_ms=round(elapsed_ms))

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


def garantir_schema_fila():
    """Migração aditiva para a fila de instalações existentes."""
    inspector = inspect(engine)
    if "documentos" not in inspector.get_table_names():
        return
    colunas = {c["name"] for c in inspector.get_columns("documentos")}
    if engine.dialect.name not in ("postgresql", "sqlite"):
        return
    guarda = "IF NOT EXISTS " if engine.dialect.name == "postgresql" else ""
    novas = {"fila_lote": "BOOLEAN NOT NULL DEFAULT false", "erro_processamento": "VARCHAR(50)"}
    with engine.begin() as conn:
        for nome, tipo in novas.items():
            if nome not in colunas:
                conn.execute(text(f"ALTER TABLE documentos ADD COLUMN {guarda}{nome} {tipo}"))
        # Preserva a classificação dos lotes anteriores à nova coluna antes
        # que o expurgo da trilha (já na main) possa remover seus eventos.
        if "log_auditoria" in inspector.get_table_names():
            conn.execute(text(
                "UPDATE documentos SET fila_lote = TRUE WHERE fila_lote = FALSE AND EXISTS ("
                "SELECT 1 FROM log_auditoria WHERE log_auditoria.doc_id = documentos.doc_id "
                "AND log_auditoria.acao = 'upload_documento' AND log_auditoria.detalhe = 'lote_aguardando')"
            ))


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
    aceita PDF) e a rota salvar-censurado a gravava com ponto. Idempotente:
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
    """Cria as colunas de tenant e alinha os dados ja existentes.

    `criar_telas()` roda antes e cria a tabela `organizacao`. Aqui so
    acrescentamos `organizacao_id` em `usuario` e `equipe`, que em bancos
    existentes nao tem a coluna.

    Os registros sem organizacao vao para uma unica organizacao legada. Criar
    uma organizacao por equipe mudaria quem enxerga o que, e essa decisao e de
    negocio; enquanto ela nao for tomada, o comportamento atual e preservado.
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


def _preencher_organizacoes_pendentes():
    """Backfill das linhas sem organizacao, uma vez, em qualquer boot."""
    # Import local: `app.core.tenancy` importa os models, que importam este
    # modulo. Dentro da funcao o `app.database` ja esta carregado.
    from app.core.tenancy import EMAIL_SENTINEL_LOGIN, ORGANIZACAO_LEGADA_NOME
    from app.models.equipe import Equipe
    from app.models.organizacao import Organizacao
    from app.models.usuario import Usuario

    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        pendentes = (
            db.query(Usuario).filter(Usuario.organizacao_id.is_(None), Usuario.email != EMAIL_SENTINEL_LOGIN).count()
            + db.query(Equipe).filter(Equipe.organizacao_id.is_(None)).count()
        )
        if pendentes == 0:
            return

        legada = (
            db.query(Organizacao)
            .filter(Organizacao.nome == ORGANIZACAO_LEGADA_NOME)
            .order_by(Organizacao.organizacao_id)
            .first()
        )
        if not legada:
            legada = Organizacao(nome=ORGANIZACAO_LEGADA_NOME)
            db.add(legada)
            db.flush()

        atualizadas = (
            db.query(Usuario)
            .filter(Usuario.organizacao_id.is_(None), Usuario.email != EMAIL_SENTINEL_LOGIN)
            .update(
                {Usuario.organizacao_id: legada.organizacao_id},
                synchronize_session=False,
            )
        )
        atualizadas += (
            db.query(Equipe)
            .filter(Equipe.organizacao_id.is_(None))
            .update(
                {Equipe.organizacao_id: legada.organizacao_id},
                synchronize_session=False,
            )
        )
        db.commit()
        emitir_operacional("vincular_organizacao_legada")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    criar_tabelas()


def garantir_schema_retencao(bind=None):
    """008: estado recuperável, prazo e fingerprint de continuidade; sem backfill."""
    bind = bind if bind is not None else engine
    inspector = inspect(bind)
    if "documentos" not in inspector.get_table_names():
        return
    colunas = {c["name"] for c in inspector.get_columns("documentos")}
    with bind.begin() as conn:
        for nome, tipo in (("excluido_em", "TIMESTAMP"), ("expurgo_em", "TIMESTAMP"),
                           ("hash_versao_lixeira", "VARCHAR(64)")):
            if nome not in colunas:
                condicao = "IF NOT EXISTS " if bind.dialect.name == "postgresql" else ""
                conn.execute(text(f"ALTER TABLE documentos ADD COLUMN {condicao}{nome} {tipo}"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS idx_documentos_lixeira ON documentos(ativo, expurgo_em)"))


def garantir_schema_integridade(bind=None):
    """010: hash da versão censurada nova; legado permanece NULL."""
    bind = bind if bind is not None else engine
    inspector = inspect(bind)
    if "documentos" not in inspector.get_table_names():
        return
    if "hash_censurado" in {c["name"] for c in inspector.get_columns("documentos")}:
        return
    with bind.begin() as conn:
        condicao = "IF NOT EXISTS " if bind.dialect.name == "postgresql" else ""
        conn.execute(text(f"ALTER TABLE documentos ADD COLUMN {condicao}hash_censurado VARCHAR(64)"))


def garantir_schema_aprovacoes(bind=None):
    """009: aprovação adicional, sem alterar registros ou cargos legados."""
    from app.models.solicitacao_desmascaramento import SolicitacaoDesmascaramento
    SolicitacaoDesmascaramento.__table__.create(bind=bind if bind is not None else engine, checkfirst=True)
