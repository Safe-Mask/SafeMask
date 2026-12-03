"""Solicitações e decisões de desmascaramento sob a matriz vigente."""
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core import aprovacao_desmascaramento as aprovacao
from app.core.current_user import get_current_user
from app.database import get_db
from app.models.usuario import Usuario

router = APIRouter(prefix="/documentos", tags=["Aprovação de desmascaramento"])


class Pedido(BaseModel):
    model_config = ConfigDict(extra="forbid")
    versao: Literal["original", "parcial"]
    motivo: Literal["verificacao", "auditoria", "atividade_autorizada"]


class Decisao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    acao: Literal["aprovar", "recusar", "revogar"]


@router.post("/{doc_id}/solicitacoes-desmascaramento", status_code=status.HTTP_201_CREATED)
def solicitar(doc_id: int, pedido: Pedido, request: Request, db: Session = Depends(get_db),
              usuario: Usuario = Depends(get_current_user)):
    return aprovacao.criar(db, request, usuario, doc_id, pedido.versao, pedido.motivo)


@router.get("/{doc_id}/solicitacoes-desmascaramento")
def listar(doc_id: int, response: Response, db: Session = Depends(get_db),
           usuario: Usuario = Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    return aprovacao.listar(db, usuario, doc_id)


@router.post("/{doc_id}/solicitacoes-desmascaramento/{solicitacao_id}/decisao")
def decidir(doc_id: int, solicitacao_id: int, decisao: Decisao, request: Request,
            db: Session = Depends(get_db), usuario: Usuario = Depends(get_current_user)):
    return aprovacao.decidir(db, request, usuario, doc_id, solicitacao_id, decisao.acao)
