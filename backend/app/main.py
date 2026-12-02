import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware import Middleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse

from app.core import fila, seed_instalacao, service_config, watch_manager
from app.core.config import CORS_ORIGIN_REGEX, CORS_ORIGINS, descrever
from app.core.http_headers import HeadersSegurancaMiddleware
from app.core.troca_senha import MiddlewareTrocaSenhaObrigatoria
from app.database import (
    Base,
    SessionLocal,
    corrigir_extensao_documentos,
    engine,
    garantir_indices,
    garantir_schema_auditoria,
    garantir_schema_documentos,
    garantir_schema_documentos_origem,
    garantir_schema_equipes,
    garantir_schema_organizacoes,
    recalcular_niveis_documentos,
)
from app.models.cargo import Cargo
from app.routes import auditoria, auth, configuracao, dashboard, documentos, equipes

logger = logging.getLogger(__name__)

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
        expose_headers=["Content-Disposition"],
    ),
    # Ultimo na cadeia: so recusa quem tem troca de senha pendente (admin do
    # 1o boot), depois de CORS resolver o preflight.
    Middleware(MiddlewareTrocaSenhaObrigatoria),
]

app = FastAPI(
    title="API",
    description="API para SafeMask",
    version="0.1.0",
    middleware=middleware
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

Base.metadata.create_all(bind=engine)
garantir_schema_equipes()
garantir_schema_documentos()
garantir_schema_documentos_origem()
recalcular_niveis_documentos()
corrigir_extensao_documentos()
# Antes de garantir_indices(): os indices de tenant so podem ser criados
# depois que as colunas organizacao_id existirem.
garantir_schema_organizacoes()
# Colunas de contexto e indices da trilha de auditoria.
garantir_schema_auditoria()
garantir_indices()
seed_cargos()

# Configuracao de instalacao: pasta base, porta e equipe padrao da empresa
# (service.yaml ao lado do exe). Nada quebrado no boot quando o arquivo
# falta ou tem valor invalido.
CONFIG = service_config.carregar()
logger.info("Configuracao do servico: %s", CONFIG.descritor())

# Instalacao nova: organiza unica + admin + equipe padrao (idempotente).
# `SAFEMASK_ADMIN_SENHA` permite dev/teste com uma senha conhecida; sem ela,
# o boot gera a senha provisoria aleatoria e imprime no log.
seed_instalacao.semear(
    SessionLocal(),
    senha_inicial=os.environ.get("SAFEMASK_ADMIN_SENHA") or None,
)

WATCH = watch_manager.obter_gerenciador(CONFIG)
WATCH.iniciar()

logger.info("Configuracao ativa: %s", descrever())

app.include_router(auth.router)
app.include_router(configuracao.router)
app.include_router(dashboard.router)
app.include_router(equipes.router)
app.include_router(documentos.router)
app.include_router(auditoria.router)

DIRETORIO_CLIENT = (
    Path(__file__).resolve().parents[2] / "client" / "dist"
).resolve()
ARQUIVO_INDEX = DIRETORIO_CLIENT / "index.html"


@app.get("/health")
def health():
    return {"status": "online", "mensagem": "Bem vindo a API"}


if ARQUIVO_INDEX.is_file():
    def _index_do_client() -> HTMLResponse:
        html = ARQUIVO_INDEX.read_text(encoding="utf-8")
        # Quando o proprio backend serve o client, a API esta na mesma origem:
        # o client ja entra configurado (sem tela de servidor e sem CORS).
        html = html.replace(
            "</head>",
            "<script>window.__SAFEMASK_ORIGIN__=window.location.origin;</script>"
            "</head>",
            1,
        )
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    # Prefixos da API: um path nao casado aqui e 404 de verdade, nunca o
    # index.html do client (senao um GET /auth/inexistente responderia 200).
    PREFIXOS_API = {
        "auth",
        "configuracao",
        "dashboard",
        "equipes",
        "documentos",
        "auditoria",
    }

    @app.get("/{caminho:path}", include_in_schema=False)
    def servir_client(caminho: str):
        if caminho.split("/", 1)[0] in PREFIXOS_API:
            raise HTTPException(status_code=404, detail="Not Found")
        alvo = (DIRETORIO_CLIENT / caminho).resolve()
        if caminho and alvo.is_file() and alvo.is_relative_to(DIRETORIO_CLIENT):
            return FileResponse(alvo)
        return _index_do_client()
else:
    @app.get("/")
    def home():
        return {"status": "online", "mensagem": "Bem vindo a API"}


@app.on_event("shutdown")
def desligar_servico():
    """Nenhuma tarefa de scan/watch fica pela metade na hora do desligamento."""
    WATCH.parar()
    fila.desligar()
