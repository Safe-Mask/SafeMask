from sqlalchemy import BIGINT, TIMESTAMP, Boolean, Column, ForeignKey, Integer, String
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class Documento(Base):
    __tablename__ = "documentos"

    doc_id = Column(Integer, primary_key=True, index=True)
    user_team_id = Column(Integer, ForeignKey("usuario_equipe.user_team_id", ondelete="CASCADE"), nullable=False, index=True)
    nome_original = Column(String(255), nullable=False)
    extensao = Column(String(20), nullable=False)
    tamanho_bytes = Column(BIGINT, nullable=False)
    nivel_seguranca = Column(Integer, nullable=False)
    chave_criptografica = Column(String(255), nullable=False)
    hash_documento = Column(String(255), nullable=False)
    # Nulo em artefatos legados: nunca preencher a partir de bytes históricos.
    hash_censurado = Column(String(64), nullable=True)
    criado_em = Column(TIMESTAMP, server_default=func.now())
    caminho_storage = Column(String(500), nullable=False)
    ativo = Column(Boolean, nullable=False, default=True, server_default="true")
    excluido_em = Column(TIMESTAMP, nullable=True)
    expurgo_em = Column(TIMESTAMP, nullable=True)
    hash_versao_lixeira = Column(String(64), nullable=True)
    status_processamento = Column(String(50), nullable=False)
    cpf_censurados = Column(Integer, nullable=False, default=0, server_default="0")
    # Identifica tarefas persistidas e erros sem conteúdo sensível.
    fila_lote = Column(Boolean, nullable=False, default=False, server_default="false")
    erro_processamento = Column(String(50), nullable=True)

    usuario_equipe = relationship("UsuarioEquipe", back_populates="documentos")
    dados_sensiveis = relationship("DadoSensivel", back_populates="documento", cascade="all, delete-orphan")

    solicitacoes_desmascaramento = relationship("SolicitacaoDesmascaramento", cascade="all, delete-orphan")
