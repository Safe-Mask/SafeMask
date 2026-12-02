"""Configuracao da pasta base em runtime: yaml, gerente e rota."""

from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from app.core import service_config, watch_manager
from app.core.security import criar_token_jwt
from app.main import app
from app.models import Documento, LogAuditoria
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe
from app.routes import configuracao as configuracao_routes
from app.routes import documentos as documentos_routes
from tests.conftest import CONTEUDO_PDF


def _auth(usuario):
    token = criar_token_jwt({"sub": usuario.email, "nome": usuario.nome})
    return {"Authorization": f"Bearer {token}"}


def _sessao_do_seed(seed):
    return sessionmaker(autocommit=False, autoflush=False, bind=seed["db"].get_bind())


def _membro(seed):
    db = seed["db"]
    pessoa = Usuario(
        nome="Membro",
        email="membro@safemask.example.com",
        senha_hash="x",
        organizacao_id=seed["organizacao"].organizacao_id,
    )
    db.add(pessoa)
    db.flush()
    db.add(UsuarioEquipe(
        user_id=pessoa.user_id,
        team_id=seed["equipe_a"].team_id,
        cargo_id=seed["cargo_membro"].cargo_id,
    ))
    db.commit()
    return pessoa


def test_gerente_reconfigura_ingere_e_persiste(seed, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(documentos_routes, "ORIGINAIS_DIR", tmp_path / "originais")
    agendas = []
    monkeypatch.setattr(watch_manager.fila, "agendar", lambda funcao, *args: agendas.append(args))

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "contrato.pdf").write_bytes(CONTEUDO_PDF)

    gerente = watch_manager.GerenciadorWatch(
        service_config.ConfigService(), sessionmaker=_sessao_do_seed(seed)
    )
    try:
        estado = gerente.reconfigurar(inbox)
        assert estado["watch_ativo"] is True
        assert estado["pasta_base"] == str(inbox.resolve())

        # A thread pode ter ingerido antes; o ciclo manual fecha a corrida.
        gerente.escanear_agora()

        documento = seed["db"].query(Documento).one()
        assert agendas == [(documento.doc_id,)]
        assert estado_persistido(tmp_path).pasta_base == inbox.resolve()
    finally:
        gerente.parar()


def estado_persistido(tmp_path: Path) -> service_config.ConfigService:
    (tmp_path / "service.yaml").is_file()
    return service_config.carregar(env={})


def test_gerente_recusa_pasta_invalida_e_mantem_watch(seed, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gerente = watch_manager.GerenciadorWatch(
        service_config.ConfigService(), sessionmaker=_sessao_do_seed(seed)
    )
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    try:
        gerente.reconfigurar(inbox)
        with pytest.raises(watch_manager.ErroConfiguracao):
            gerente.reconfigurar(tmp_path / "nao-existe")
        assert gerente.status()["watch_ativo"] is True
        assert gerente.status()["pasta_base"] == str(inbox.resolve())
    finally:
        gerente.parar()


def test_put_pasta_base_exige_lider_e_valida_caminho(client, seed, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gerente = watch_manager.GerenciadorWatch(
        service_config.ConfigService(), sessionmaker=_sessao_do_seed(seed)
    )
    app.dependency_overrides[configuracao_routes.gerenciador] = lambda: gerente
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    try:
        resposta = client.put(
            "/configuracao/pasta-base",
            json={"caminho": str(inbox)},
            headers=_auth(seed["usuario"]),
        )
        assert resposta.status_code == 200, resposta.text
        assert resposta.json()["watch_ativo"] is True

        membro = _membro(seed)
        negado = client.put(
            "/configuracao/pasta-base",
            json={"caminho": str(inbox)},
            headers=_auth(membro),
        )
        assert negado.status_code == 403

        invalido = client.put(
            "/configuracao/pasta-base",
            json={"caminho": str(tmp_path / "nao-existe")},
            headers=_auth(seed["usuario"]),
        )
        assert invalido.status_code == 400
    finally:
        gerente.parar()
        app.dependency_overrides.pop(configuracao_routes.gerenciador, None)

    evento = seed["db"].query(LogAuditoria).filter_by(acao="configurar_pasta").first()
    assert evento is not None


def test_get_configuracao_disponivel_para_autenticado(client, seed, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gerente = watch_manager.GerenciadorWatch(
        service_config.ConfigService(), sessionmaker=_sessao_do_seed(seed)
    )
    app.dependency_overrides[configuracao_routes.gerenciador] = lambda: gerente
    try:
        resposta = client.get("/configuracao", headers=_auth(seed["usuario"]))
        assert resposta.status_code == 200
        assert resposta.json()["watch_ativo"] is False
    finally:
        gerente.parar()
        app.dependency_overrides.pop(configuracao_routes.gerenciador, None)
