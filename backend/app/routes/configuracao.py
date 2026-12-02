"""Configuracao da pasta base pelo client, sem reiniciar o servico.

O fluxo de instalacao classica usa `service.yaml`, mas o MVP precisa que o
usuario abra o app e escolha a pasta. A rota grava a escolha no yaml, reconfigura
o watch em memoria e devolve o estado real (ativo, ultimo ciclo, falhas).
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core import watch_manager
from app.core.audit import (
    ACAO_CONFIGURAR_PASTA,
    ACAO_ESCANEAR_PASTA,
    RESULTADO_FALHA,
    registrar,
)
from app.core.autorizacao import NIVEL_LIDER, maior_cargo
from app.core.current_user import get_current_user
from app.database import get_db
from app.models.usuario import Usuario
from app.schemas.configuracao import PastaBaseUpdate

router = APIRouter(prefix="/configuracao", tags=["Configuracao"])
logger = logging.getLogger(__name__)

SEM_PERMISSAO = "Apenas lideres podem alterar a pasta monitorada."


def exigir_lider(db: Session, usuario: Usuario) -> None:
    """Enquanto nao existe admin global, a configuracao fica com o lider."""
    cargo = maior_cargo(db, usuario)
    if cargo is None or cargo["nivel"] < NIVEL_LIDER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=SEM_PERMISSAO,
        )


def gerenciador() -> watch_manager.GerenciadorWatch:
    return watch_manager.obter_gerenciador()


@router.get("", response_model=dict)
def consultar_configuracao(
    usuario_atual: Usuario = Depends(get_current_user),
    gerenciador_watch: watch_manager.GerenciadorWatch = Depends(gerenciador),
):
    """Estado do watch e da pasta atual, usado pela tela de documentos."""
    return gerenciador_watch.status()


@router.put("/pasta-base", response_model=dict)
def definir_pasta_base(
    payload: PastaBaseUpdate,
    request: Request,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user),
    gerenciador_watch: watch_manager.GerenciadorWatch = Depends(gerenciador),
):
    """Escolhe a pasta local monitorada e ja roda o primeiro ciclo."""
    exigir_lider(db, usuario_atual)

    try:
        estado = gerenciador_watch.reconfigurar(payload.caminho)
    except (watch_manager.ErroConfiguracao, ValueError, OSError) as exc:
        registrar(
            db, request, usuario_atual.user_id, ACAO_CONFIGURAR_PASTA,
            resultado=RESULTADO_FALHA, detalhe="pasta_base invalida",
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    criados = 0
    if estado.get("watch_ativo"):
        try:
            criados = gerenciador_watch.escanear_agora()
        except watch_manager.ErroConfiguracao as exc:
            logger.warning("Watch subiu sem varredura imediata: %s", exc)

    registrar(
        db, request, usuario_atual.user_id, ACAO_CONFIGURAR_PASTA,
        detalhe=f"pasta_base configurada; primeiro_ciclo={criados}",
    )
    return {
        "mensagem": "Pasta monitorada atualizada.",
        "documentos_ingeridos_agora": criados,
        **gerenciador_watch.status(),
    }


@router.post("/escanear", response_model=dict)
def escanear_pasta_agora(
    request: Request,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user),
    gerenciador_watch: watch_manager.GerenciadorWatch = Depends(gerenciador),
):
    """Forca uma varredura completa sem esperar o intervalo do watch."""
    exigir_lider(db, usuario_atual)

    try:
        criados = gerenciador_watch.escanear_agora()
    except watch_manager.ErroConfiguracao as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    registrar(
        db, request, usuario_atual.user_id, ACAO_ESCANEAR_PASTA,
        detalhe=f"documentos_ingeridos={criados}",
    )
    return {
        "mensagem": "Varredura concluida.",
        "documentos_ingeridos_agora": criados,
        **gerenciador_watch.status(),
    }
