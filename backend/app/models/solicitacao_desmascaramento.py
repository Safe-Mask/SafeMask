from sqlalchemy import TIMESTAMP, Column, ForeignKey, Integer, String, UniqueConstraint

from app.database import Base


class SolicitacaoDesmascaramento(Base):
    """Aprovação contextual, nunca alteração de cargo ou exceção à matriz."""

    __tablename__ = "solicitacao_desmascaramento"
    __table_args__ = (
        UniqueConstraint("doc_id", "solicitante_id", "versao", "slot_ativo",
                         name="uq_solicitacao_desmascaramento_ativa"),
    )

    solicitacao_id = Column(Integer, primary_key=True)
    doc_id = Column(Integer, ForeignKey("documentos.doc_id", ondelete="CASCADE"), nullable=False, index=True)
    # IDs congelados não concedem autorização: vínculos reais são reconsultados.
    team_id = Column(Integer, nullable=False)
    organizacao_id = Column(Integer, nullable=False)
    solicitante_id = Column(Integer, nullable=False)
    vinculo_solicitante_id = Column(Integer, nullable=False)
    cargo_solicitante_id = Column(Integer, nullable=False)
    nivel_solicitante = Column(Integer, nullable=False)
    decisor_id = Column(Integer, nullable=True)
    vinculo_decisor_id = Column(Integer, nullable=True)
    versao = Column(String(10), nullable=False)
    motivo = Column(String(30), nullable=False)
    assinatura_documento = Column(String(64), nullable=False)
    estado = Column(String(12), nullable=False)
    # Um único pedido pendente/aprovado por pessoa, documento e versão.
    # NULL permite registrar históricos encerrados sem reutilizar seus IDs.
    slot_ativo = Column(Integer, nullable=True)
    criado_em = Column(TIMESTAMP, nullable=False)
    decidido_em = Column(TIMESTAMP, nullable=True)
    expira_em = Column(TIMESTAMP, nullable=False)
