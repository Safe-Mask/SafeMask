from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware import Middleware
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from app.core import fila, retencao_auditoria
from app.core.config import CORS_ORIGIN_REGEX, CORS_ORIGINS
from app.core.empresa import inicializar_empresa
from app.core.http_headers import HeadersSegurancaMiddleware
from app.core.logs_operacionais import emitir_operacional
from app.database import (
    Base,
    SessionLocal,
    corrigir_extensao_documentos,
    engine,
    garantir_indices,
    garantir_schema_aprovacoes,
    garantir_schema_auditoria,
    garantir_schema_documentos,
    garantir_schema_equipes,
    garantir_schema_fila,
    garantir_schema_integridade,
    garantir_schema_organizacoes,
    garantir_schema_retencao,
)
from app.migrations import aplicar
from app.models.cargo import Cargo
from app.routes import aprovacoes, auditoria, auth, dashboard, documentos, equipes

middleware = [
    # Headers primeiro: assim valem tambem para as respostas JSON e para os
    # arquivos, sem depender de cada rota lembrar de aplica-los.
    Middleware(HeadersSegurancaMiddleware),
    Middleware(
        CORSMiddleware,
        # Lista explicita: com allow_credentials=True, "*" faria o navegador
        # descartar o header e a API responder sem Access-Control-Allow-Origin.
        allow_origins=CORS_ORIGINS,
        allow_origin_regex=CORS_ORIGIN_REGEX,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        # Sem isso o navegador esconde o nome do arquivo nos downloads feitos
        # por fetch (ex.: exportacao da auditoria em CSV).
        expose_headers=["Content-Disposition", "X-SafeMask-Integridade"],
    )
]

@asynccontextmanager
async def lifespan(_app):
    await run_in_threadpool(documentos.recuperar_fila)
    try:
        await run_in_threadpool(retencao_auditoria.iniciar_agendamento)
        yield
    finally:
        retencao_auditoria.parar_agendamento()
        await run_in_threadpool(fila.desligar)


app = FastAPI(
    title="API",
    description="API para SafeMask",
    version="0.1.0",
    middleware=middleware,
    lifespan=lifespan,
)

def seed_cargos():
    """Garante que os cargos minimos existam no banco (lider/supervisor/membro)."""
    db = SessionLocal()
    try:
        for nome, nivel, descricao in [
            ("lider", 3, "Gerencia equipe, define cargos e adiciona membros"),
            ("supervisor", 2, "Pode adicionar membros à equipe"),
            ("membro", 1, "Apenas visualiza documentos"),
        ]:
            existe = db.query(Cargo).filter(Cargo.nome == nome).first()
            if not existe:
                db.add(Cargo(nome=nome, nivel=nivel, descricao=descricao))
        db.commit()
    finally:
        db.close()

def finalizar_boot():
    seed_cargos()
    with SessionLocal() as db:
        inicializar_empresa(db)


aplicar(
    engine,
    [
        ("001_equipes", garantir_schema_equipes),
        ("002_documentos", garantir_schema_documentos),
        ("003_extensao", corrigir_extensao_documentos),
        ("004_organizacoes", garantir_schema_organizacoes),
        ("005_auditoria", garantir_schema_auditoria),
        ("006_indices", garantir_indices),
        ("007_fila", garantir_schema_fila),
        ("008_retencao_documentos", garantir_schema_retencao),
        ("009_aprovacoes_desmascaramento", garantir_schema_aprovacoes),
        ("010_integridade_artefatos", garantir_schema_integridade),
    ],
    preparar=lambda: Base.metadata.create_all(bind=engine),
    finalizar=finalizar_boot,
)

emitir_operacional("configuracao_ativa")

app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(equipes.router)
app.include_router(documentos.router)
app.include_router(aprovacoes.router)
app.include_router(auditoria.router)

@app.get("/")
def home():
    return{"status": "online", "mensagem": "Bem vindo a API"}
