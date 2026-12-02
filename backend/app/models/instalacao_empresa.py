from sqlalchemy import CheckConstraint, Column, ForeignKey, Integer

from app.database import Base


class InstalacaoEmpresa(Base):
    """Marcador persistente da instalação dedicada, nunca pelo nome do tenant."""

    __tablename__ = "instalacao_empresa"
    __table_args__ = (CheckConstraint("id = 1", name="ck_instalacao_empresa_unica"),)

    id = Column(Integer, primary_key=True)
    organizacao_id = Column(Integer, ForeignKey("organizacao.organizacao_id"), unique=True, nullable=False)
