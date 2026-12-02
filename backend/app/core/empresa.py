"""Instalação empresarial opcional (#285): primeiro líder e convites restritos.

O marcador persistente impede a reabertura de cadastro público se a flag do
ambiente for removida e identifica o tenant pelo ID, nunca por nome.
"""
import os
import secrets

from fastapi import HTTPException, status
from jose import JWTError, jwt
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import autorizacao, tenancy
from app.core.security import ALGORITHM, SECRET_KEY, criar_token_jwt_com_expiry, hash_senha
from app.models.cargo import Cargo
from app.models.equipe import Equipe
from app.models.instalacao_empresa import InstalacaoEmpresa
from app.models.organizacao import Organizacao
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe

TIPO_CONVITE = "convite_empresa"
MINUTOS_CONVITE = 24 * 60


def _modo_configurado() -> bool:
    valor = os.getenv("SAFEMASK_MODO_EMPRESA", "").strip().lower()
    if valor in {"", "false", "0"}:
        return False
    if valor in {"true", "1"}:
        return True
    raise RuntimeError("SAFEMASK_MODO_EMPRESA deve ser true ou false.")


def _texto_obrigatorio(chave: str, limite: int) -> str:
    valor = os.getenv(chave, "").strip()
    if not valor or len(valor) > limite:
        raise RuntimeError(f"Configure {chave} para iniciar a instalação empresarial.")
    return valor


def _validar_configuracao_inicial() -> tuple[str, str, str, str]:
    empresa = _texto_obrigatorio("SAFEMASK_EMPRESA_NOME", 150)
    nome = _texto_obrigatorio("SAFEMASK_ADMIN_NOME", 120)
    email = _texto_obrigatorio("SAFEMASK_ADMIN_EMAIL", 129).lower()
    try:
        email = str(TypeAdapter(EmailStr).validate_python(email)).lower()
    except ValidationError:
        raise RuntimeError("SAFEMASK_ADMIN_EMAIL inválido.") from None
    if len(email) > 129:
        raise RuntimeError("SAFEMASK_ADMIN_EMAIL inválido.")
    senha = os.getenv("SAFEMASK_ADMIN_SENHA", "")
    # Bcrypt não diferencia os bytes após 72.
    if len(senha.strip()) < 12 or len(senha.encode("utf-8")) > 72:
        raise RuntimeError("SAFEMASK_ADMIN_SENHA exige pelo menos 12 caracteres (até 72 bytes).")
    return empresa, nome, email, senha


def inicializar_empresa(db: Session) -> None:
    """Bootstrap atômico em banco vazio, sem redefinir senhas em reinícios."""
    try:
        if not _modo_configurado() and db.get(InstalacaoEmpresa, 1) is None:
            return
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("LOCK TABLE instalacao_empresa IN EXCLUSIVE MODE"))
        existente = db.get(InstalacaoEmpresa, 1)
        if existente is not None:
            if db.query(Organizacao).count() != 1 or db.get(Organizacao, existente.organizacao_id) is None:
                raise RuntimeError("Instalação empresarial inconsistente: confira o banco antes de iniciar.")
            db.commit()
            return
        if db.query(Organizacao).first() or db.query(Usuario).first() or db.query(Equipe).first():
            raise RuntimeError("O primeiro bootstrap empresarial requer um banco vazio de usuários e equipes.")
        empresa, nome, email, senha = _validar_configuracao_inicial()
        cargo = db.query(Cargo).filter(Cargo.nome == "lider", Cargo.nivel == autorizacao.NIVEL_LIDER).first()
        if cargo is None:
            raise RuntimeError("Cargo inicial de líder indisponível.")
        organizacao = tenancy.criar(db, empresa)
        usuario = Usuario(nome=nome, email=email, senha_hash=hash_senha(senha), organizacao_id=organizacao.organizacao_id)
        equipe = Equipe(nome="Equipe inicial", organizacao_id=organizacao.organizacao_id)
        db.add_all([usuario, equipe])
        db.flush()
        db.add(UsuarioEquipe(user_id=usuario.user_id, team_id=equipe.team_id, cargo_id=cargo.cargo_id))
        db.add(InstalacaoEmpresa(id=1, organizacao_id=organizacao.organizacao_id))
        db.commit()
    except Exception:
        db.rollback()
        raise


def organizacao_da_instalacao(db: Session) -> int | None:
    marcador = db.get(InstalacaoEmpresa, 1)
    if marcador is not None:
        return marcador.organizacao_id
    if _modo_configurado():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Instalação empresarial ainda não inicializada.")
    return None


def emitir_convite(db: Session, usuario: Usuario, equipe_id: int, email: str) -> str:
    organizacao_id = organizacao_da_instalacao(db)
    if organizacao_id is None:
        raise HTTPException(status_code=404, detail="Convites empresariais indisponíveis nesta instalação.")
    if usuario.organizacao_id != organizacao_id:
        raise HTTPException(status_code=404, detail="Equipe não encontrada.")
    cargo = autorizacao.cargo_na_equipe(db, usuario, equipe_id)
    if not cargo:
        raise HTTPException(status_code=404, detail="Equipe não encontrada.")
    if cargo["nivel"] < autorizacao.NIVEL_LIDER:
        raise HTTPException(status_code=403, detail="Apenas líderes da equipe podem emitir convites.")
    email = email.lower()
    if len(email) > 129:
        raise HTTPException(status_code=422, detail="E-mail excede o limite permitido.")
    if db.query(Usuario).filter(func.lower(Usuario.email) == email).first():
        raise HTTPException(status_code=409, detail="Esta conta já está cadastrada.")
    return criar_token_jwt_com_expiry({
        "sub": email, "org": organizacao_id, "team": equipe_id,
        "issuer_id": usuario.user_id, "issuer_tv": usuario.token_version or 0,
        "jti": secrets.token_urlsafe(24),
    }, minutes=MINUTOS_CONVITE, tipo=TIPO_CONVITE)


def _convite_invalido() -> HTTPException:
    return HTTPException(status_code=403, detail="Convite empresarial inválido, expirado ou ausente.")


def _equipe_do_convite(db: Session, token: str | None, email: str, organizacao_id: int) -> Equipe:
    if not token:
        raise _convite_invalido()
    try:
        dados = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM], options={"require_exp": True})
        if dados.get("typ") != TIPO_CONVITE or dados.get("sub") != email or dados.get("org") != organizacao_id:
            raise _convite_invalido()
        if not all(type(dados.get(chave)) is int for chave in ("team", "issuer_id", "issuer_tv")):
            raise _convite_invalido()
    except JWTError:
        raise _convite_invalido() from None
    equipe = db.get(Equipe, dados["team"])
    emissor = db.get(Usuario, dados["issuer_id"])
    if equipe is None or equipe.organizacao_id != organizacao_id or emissor is None:
        raise _convite_invalido()
    if emissor.organizacao_id != organizacao_id or (emissor.token_version or 0) != dados["issuer_tv"]:
        raise _convite_invalido()
    cargo = autorizacao.cargo_na_equipe(db, emissor, equipe.team_id)
    if not cargo or cargo["nivel"] < autorizacao.NIVEL_LIDER:
        raise _convite_invalido()
    return equipe


def cadastrar_convidado(db: Session, organizacao_id: int, *, nome: str, email: str, senha: str, convite: str | None) -> tuple[Usuario, int]:
    """Cadastro e vínculo atômicos. O cliente não define cargo; nasce membro."""
    email = email.lower()
    if len(email) > 129 or len(senha.encode("utf-8")) > 72 or not nome.strip():
        raise HTTPException(status_code=422, detail="Dados de cadastro inválidos.")
    equipe = _equipe_do_convite(db, convite, email, organizacao_id)
    if db.query(Usuario).filter(func.lower(Usuario.email) == email).first():
        raise HTTPException(status_code=409, detail="Esta conta já está cadastrada.")
    cargo = db.query(Cargo).filter(Cargo.nome == "membro", Cargo.nivel == autorizacao.NIVEL_MEMBRO).first()
    if cargo is None:
        raise HTTPException(status_code=503, detail="Cargo inicial de membro indisponível.")
    usuario = Usuario(nome=nome.strip(), email=email, senha_hash=hash_senha(senha), organizacao_id=organizacao_id)
    try:
        db.add(usuario)
        db.flush()
        db.add(UsuarioEquipe(user_id=usuario.user_id, team_id=equipe.team_id, cargo_id=cargo.cargo_id))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Não foi possível concluir o cadastro; confira se a conta já existe.") from None
    return usuario, equipe.team_id
