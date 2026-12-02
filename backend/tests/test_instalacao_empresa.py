"""#285: empresa dedicada, bootstrap e convites de menor privilégio."""
import pytest
from sqlalchemy import func

from app.core.security import hash_senha, verificar_senha
from app.models.cargo import Cargo
from app.models.equipe import Equipe
from app.models.organizacao import Organizacao
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe

ADMIN_EMAIL = 'admin@empresa.example.com'
ADMIN_SENHA = 'Senha!Exclusiva285'
MEMBRO_EMAIL = 'pessoa@empresa.example.com'
MEMBRO_SENHA = 'Senha!Membro285'


@pytest.fixture
def cargos(db_session):
    db_session.add_all([Cargo(nome=nome, nivel=nivel) for nome, nivel in [('lider', 3), ('supervisor', 2), ('membro', 1)]])
    db_session.commit()


@pytest.fixture
def configuracao_empresa(monkeypatch):
    for chave, valor in {
        'SAFEMASK_MODO_EMPRESA': 'true', 'SAFEMASK_EMPRESA_NOME': 'Empresa Fictícia',
        'SAFEMASK_ADMIN_NOME': 'Admin Fictício', 'SAFEMASK_ADMIN_EMAIL': ADMIN_EMAIL,
        'SAFEMASK_ADMIN_SENHA': ADMIN_SENHA,
    }.items():
        monkeypatch.setenv(chave, valor)


def _cadastro(client, email=MEMBRO_EMAIL, **extras):
    return client.post('/auth/cadastro', json={'nome': 'Pessoa Fictícia', 'email': email, 'senha_hash': MEMBRO_SENHA, **extras})


def _login(client, email, senha):
    r = client.post('/auth/login', json={'email': email, 'senha_hash': senha})
    assert r.status_code == 200, r.text
    return {'Authorization': f"Bearer {r.json()['access_token']}"}


def _convite(client, team_id, headers, email=MEMBRO_EMAIL, **extras):
    return client.post(f'/equipes/{team_id}/convites', headers=headers, json={'email': email, **extras})


def test_sem_bootstrap_nao_abre_organizacao_publica(client, db_session, cargos, configuracao_empresa):
    assert _cadastro(client).status_code == 503
    assert db_session.query(Organizacao).count() == 0


def test_bootstrap_limpo_idempotente(db_session, cargos, configuracao_empresa, monkeypatch):
    from app.core.empresa import inicializar_empresa

    inicializar_empresa(db_session)
    org, admin, equipe = db_session.query(Organizacao).one(), db_session.query(Usuario).one(), db_session.query(Equipe).one()
    vinculo = db_session.query(UsuarioEquipe).one()
    assert admin.email == ADMIN_EMAIL
    assert admin.organizacao_id == equipe.organizacao_id == org.organizacao_id
    assert vinculo.user_id == admin.user_id and vinculo.team_id == equipe.team_id
    assert db_session.get(Cargo, vinculo.cargo_id).nome == 'lider'
    assert admin.senha_hash != ADMIN_SENHA and verificar_senha(ADMIN_SENHA, admin.senha_hash)
    hash_anterior = admin.senha_hash
    monkeypatch.delenv('SAFEMASK_ADMIN_SENHA')
    monkeypatch.delenv('SAFEMASK_MODO_EMPRESA')
    inicializar_empresa(db_session)
    assert db_session.query(Organizacao).count() == db_session.query(Usuario).count() == 1
    assert db_session.query(Usuario).one().senha_hash == hash_anterior


@pytest.mark.parametrize('senha', ['', 'curta'])
def test_bootstrap_recusa_senha_invalida(db_session, cargos, configuracao_empresa, monkeypatch, senha):
    from app.core.empresa import inicializar_empresa

    monkeypatch.setenv('SAFEMASK_ADMIN_SENHA', senha)
    with pytest.raises(RuntimeError, match='SAFEMASK_ADMIN_SENHA'):
        inicializar_empresa(db_session)
    assert db_session.query(Usuario).count() == db_session.query(Organizacao).count() == 0


def test_bootstrap_recusa_banco_ocupado(db_session, seed, configuracao_empresa):
    from app.core.empresa import inicializar_empresa

    with pytest.raises(RuntimeError, match='banco vazio'):
        inicializar_empresa(db_session)
    assert db_session.query(Organizacao).count() == 2


@pytest.fixture
def empresa(db_session, cargos, configuracao_empresa):
    from app.core.empresa import inicializar_empresa

    inicializar_empresa(db_session)
    return db_session.query(Equipe).one()


def test_convite_entrada_mesma_empresa_tres_perfis(client, db_session, empresa, monkeypatch):
    monkeypatch.delenv('SAFEMASK_MODO_EMPRESA')
    assert _cadastro(client).status_code == 403
    lider = _login(client, ADMIN_EMAIL.upper(), ADMIN_SENHA)
    assert _convite(client, empresa.team_id, lider, cargo='lider').status_code == 422
    convite = _convite(client, empresa.team_id, lider, MEMBRO_EMAIL.upper())
    assert convite.status_code == 201 and convite.headers.get('Cache-Control') == 'no-store'
    token = convite.json()['convite']
    assert _cadastro(client, email='outro@empresa.example.com', convite=token).status_code == 403
    assert _cadastro(client, convite='token-invalido').status_code == 403
    aceita = _cadastro(client, email=MEMBRO_EMAIL.upper(), convite=token, cargo='lider')
    assert aceita.status_code == 201
    assert aceita.json()['user']['cargo'] == 'membro'
    assert _cadastro(client, convite=token).status_code == 409
    membro = _login(client, MEMBRO_EMAIL.upper(), MEMBRO_SENHA)
    assert _convite(client, empresa.team_id, membro, email='terceiro@empresa.example.com').status_code == 403
    assert client.post('/equipes', headers=membro, json={'nome': 'Autoelevação'}).status_code == 403
    supervisor_email = 'supervisor@empresa.example.com'
    token_supervisor = _convite(client, empresa.team_id, lider, email=supervisor_email).json()['convite']
    novo = _cadastro(client, email=supervisor_email, convite=token_supervisor).json()['user']
    assert client.patch(f'/equipes/{empresa.team_id}/membros/{novo["user_id"]}', headers=lider, json={'cargo': 'supervisor'}).status_code == 200
    supervisor = _login(client, supervisor_email, MEMBRO_SENHA)
    assert _convite(client, empresa.team_id, supervisor, email='terceiro@empresa.example.com').status_code == 403
    for headers, papel in [(lider, 'lider'), (supervisor, 'supervisor'), (membro, 'membro')]:
        identidade = client.get('/auth/me', headers=headers).json()
        assert identidade['organizacao_id'] == empresa.organizacao_id and identidade['cargo'] == papel
        assert client.get(f'/equipes/{empresa.team_id}', headers=headers).status_code == 200
        assert client.get(f'/auditoria?team_id={empresa.team_id}', headers=headers).status_code == (403 if papel == 'membro' else 200)
    assert db_session.query(Organizacao).count() == 1
    assert db_session.query(Usuario).count() == 3
    from app.models.log_auditoria import LogAuditoria
    assert all(token not in (evento.detalhe or '') for evento in db_session.query(LogAuditoria).all())
    assert db_session.query(LogAuditoria).filter(LogAuditoria.acao == 'convite_empresa').count() == 2


def test_convite_nao_e_sessao_e_expira_troca_senha(client, db_session, empresa, monkeypatch):
    import app.core.empresa as empresa_core

    lider = _login(client, ADMIN_EMAIL, ADMIN_SENHA)
    token = _convite(client, empresa.team_id, lider).json()['convite']
    assert client.get('/auth/me', headers={'Authorization': f'Bearer {token}'}).status_code == 401
    admin = db_session.query(Usuario).filter(func.lower(Usuario.email) == ADMIN_EMAIL).one()
    admin.senha_hash = hash_senha('OutraSenha!285')
    admin.token_version += 1
    db_session.commit()
    assert _cadastro(client, convite=token).status_code == 403
    lider = _login(client, ADMIN_EMAIL, 'OutraSenha!285')
    monkeypatch.setattr(empresa_core, 'MINUTOS_CONVITE', -1)
    token = _convite(client, empresa.team_id, lider).json()['convite']
    assert _cadastro(client, convite=token).status_code == 403


def test_sentinela_nao_cria_segundo_tenant_no_boot(client, db_session, empresa, monkeypatch):
    from app import database
    from app.core.empresa import inicializar_empresa
    from app.core.tenancy import EMAIL_SENTINEL_LOGIN

    assert client.post('/auth/login', json={'email': 'ninguem@empresa.example.com', 'senha_hash': 'senha-inexistente'}).status_code == 401
    sentinel = db_session.query(Usuario).filter(Usuario.email == EMAIL_SENTINEL_LOGIN).one()
    monkeypatch.setattr(database, 'engine', db_session.get_bind())
    database._preencher_organizacoes_pendentes()
    db_session.expire_all()
    assert sentinel.organizacao_id is None and db_session.query(Organizacao).count() == 1
    inicializar_empresa(db_session)


def test_interface_convite():
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[2]
    assert 'id="cadastro-convite"' in (raiz / 'frontend/html/auth/cadastro.html').read_text()
    assert 'convite: convite' in (raiz / 'frontend/js/cadastro.js').read_text()
    assert 'id="inviteForm"' in (raiz / 'frontend/html/equipes/detalhe.html').read_text()
    js = (raiz / 'frontend/js/equipes/detalhe.js').read_text()
    assert 'team.convites_habilitados' in js and '/convites' in js and 'inviteToken.value' in js
