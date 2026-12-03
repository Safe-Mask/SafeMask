"""Ensaio de backup/restauração de SafeMask com PostgreSQL e PDFs fictícios.

Cria cluster próprio em loopback com senha efêmera, em pasta privada temporária. Nunca aceita
endereços de banco/armazenamento nem lê o .env. Não toca em serviços reais.
Requer PostgreSQL server/client da mesma versão e dependências do backend.
"""
import argparse
import hashlib
import json
import os
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

RAIZ = Path(__file__).resolve().parents[1]
ORIGEM = "safemask_ensaio_origem"
RESTAURADO = "safemask_ensaio_restaurado"

# Executados somente nos subprocessos do próprio laboratório; bloqueia dotenv
# e usa exclusivamente as variáveis explícitas construídas pelo orquestrador.
APP_COMUM = """
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False
import hashlib
import json
import os
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
from app.database import SessionLocal
from app.models.documentos import Documento
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe
EMAILS = ('lider@empresa.example.com', 'externo@empresa.example.com')
SENHA = 'SenhaFicticiaDoEnsaio-SomenteLocal!'
"""

SEMEAR = APP_COMUM + """
from app.core.comprovante import gerar_pdf
with TestClient(app) as c:
    for email in EMAILS:
        resposta = c.post('/auth/cadastro', json={
            'nome': 'Usuário fictício', 'email': email, 'senha_hash': SENHA})
        assert resposta.status_code == 201
    original = gerar_pdf('Original fictício', [('Teste', [
        'Somente laboratório, CPF fictício 529.982.247-25'])], 'SafeMask')
    digest = hashlib.sha256(original).hexdigest()
    with SessionLocal() as db:
        usuario = db.query(Usuario).filter_by(email=EMAILS[0]).one()
        vinculo = db.query(UsuarioEquipe).filter_by(user_id=usuario.user_id).one()
        team_id = vinculo.team_id
    login = c.post('/auth/login', json={'email': EMAILS[0], 'senha_hash': SENHA})
    assert login.status_code == 200
    headers = {'Authorization': 'Bearer ' + login.json()['access_token']}
    resposta = c.post('/documentos/upload', headers=headers,
        files={'file': ('ensaio.pdf', original, 'application/pdf')},
        data={'titulo': 'ensaio.pdf', 'nivel_seguranca': '1', 'teams': json.dumps([team_id])})
    assert resposta.status_code == 201
    assert resposta.json()['hash'] == digest and resposta.json()['status'] == 'CONCLUIDO'
    with SessionLocal() as db:
        doc = db.query(Documento).one()
        uploads = Path(os.environ['SAFEMASK_PASTA_UPLOADS'])
        censurado = uploads/'censurados'/Path(doc.caminho_storage).name
        assert doc.hash_documento == digest
        assert doc.hash_censurado == hashlib.sha256(censurado.read_bytes()).hexdigest()
"""

# Cadastro público cria outra organização; provisiona apenas o segundo líder
# fictício no mesmo tenant por ORM, sem alterar os dados de usuários existentes.
SEMEAR_APROVACOES = APP_COMUM + """
from app.core.security import hash_senha
from app.models.log_auditoria import LogAuditoria
RESPONSAVEL = 'responsavel@empresa.example.com'
with TestClient(app) as c:
    with SessionLocal() as db:
        solicitante = db.query(Usuario).filter_by(email=EMAILS[0]).one()
        vinculo = db.query(UsuarioEquipe).filter_by(user_id=solicitante.user_id).one()
        responsavel = Usuario(nome='Responsável fictício', email=RESPONSAVEL,
            organizacao_id=solicitante.organizacao_id, senha_hash=hash_senha(SENHA))
        db.add(responsavel)
        db.flush()
        db.add(UsuarioEquipe(user_id=responsavel.user_id, team_id=vinculo.team_id,
                            cargo_id=vinculo.cargo_id))
        doc_id = db.query(Documento).one().doc_id
        solicitante_id, responsavel_id = solicitante.user_id, responsavel.user_id
        db.commit()
    def login(email):
        r = c.post('/auth/login', json={'email': email, 'senha_hash': SENHA})
        assert r.status_code == 200
        return {'Authorization': 'Bearer ' + r.json()['access_token']}
    quem, decide = login(EMAILS[0]), login(RESPONSAVEL)
    original = f'/documentos/{doc_id}/original'
    rota = f'/documentos/{doc_id}/solicitacoes-desmascaramento'
    def solicitar():
        r = c.post(rota, headers=quem, json={'versao': 'original', 'motivo': 'verificacao'})
        assert r.status_code == 201
        assert r.json()['solicitante_id'] == solicitante_id
        return r.json()['solicitacao_id']
    def decidir(sid, acao, headers):
        return c.post(f'{rota}/{sid}/decisao', headers=headers, json={'acao': acao})
    assert c.get(original, headers=quem).status_code == 403
    recusada = solicitar()
    r = decidir(recusada, 'recusar', decide)
    assert r.status_code == 200 and r.json()['estado'] == 'recusada'
    assert r.json()['decisor_id'] == responsavel_id
    assert c.get(original, headers=quem).status_code == 403
    aprovada = solicitar()
    assert decidir(aprovada, 'aprovar', quem).status_code == 403
    r = decidir(aprovada, 'aprovar', decide)
    assert r.status_code == 200 and r.json()['estado'] == 'aprovada'
    assert r.json()['decisor_id'] == responsavel_id
    assert c.get(original, headers=quem).status_code == 200
    with SessionLocal() as db:
        for acao, sid in [('recusar_desmascaramento', recusada), ('aprovar_desmascaramento', aprovada)]:
            evento = db.query(LogAuditoria).filter_by(doc_id=doc_id, acao=acao,
                user_id=responsavel_id, detalhe=f'original:{sid}').one()
            assert evento.resultado == 'sucesso'
"""

# Examina o ledger sem inicializar a API; o boot não pode preencher registros
# ausentes e fazer a comparação de uma restauração incompleta passar.
VALIDAR_MIGRACOES = """
import psycopg2
with psycopg2.connect() as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT versao FROM schema_migrations")
        versoes = {linha[0] for linha in cur.fetchall()}
        assert {'009_aprovacoes_desmascaramento', '010_integridade_artefatos'} <= versoes
        cur.execute("SELECT count(*) FROM documentos WHERE hash_censurado IS NOT NULL")
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT estado FROM solicitacao_desmascaramento ORDER BY solicitacao_id")
        assert cur.fetchall() == [('recusada',), ('aprovada',)]
"""

SNAPSHOT = """
import hashlib, json, psycopg2
from psycopg2 import sql
# PGHOST aponta exclusivamente para o cluster loopback criado pelo laboratório.
dados = {}
with psycopg2.connect() as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
        tabelas = [r[0] for r in cur.fetchall()]
        for tabela in tabelas:
            cur.execute(sql.SQL('SELECT row_to_json(x)::text FROM {} x ORDER BY row_to_json(x)::text')
                        .format(sql.Identifier('public', tabela)))
            rows = [r[0] for r in cur.fetchall()]
            dados[tabela] = {'linhas': len(rows), 'sha256': hashlib.sha256(
                '\\n'.join(rows).encode()).hexdigest()}
print(json.dumps(dados))
"""

VERIFICAR = APP_COMUM + """
with TestClient(app) as c:
    headers = []
    for email in EMAILS:
        resposta = c.post('/auth/login', json={'email': email, 'senha_hash': SENHA})
        assert resposta.status_code == 200
        headers.append({'Authorization': 'Bearer ' + resposta.json()['access_token']})
    with SessionLocal() as db:
        doc = db.query(Documento).one()
        doc_id, nome, digest = doc.doc_id, Path(doc.caminho_storage).name, doc.hash_documento
        hash_censurado = doc.hash_censurado
    uploads = Path(os.environ['SAFEMASK_PASTA_UPLOADS'])
    original = (uploads/'originais'/f'{digest}.pdf').read_bytes()
    assert hashlib.sha256(original).hexdigest() == digest
    censurado = (uploads/'censurados'/nome).read_bytes()
    assert hashlib.sha256(censurado).hexdigest() == hash_censurado
    rota = f'/documentos/censurados/{doc_id}/arquivo'
    resposta = c.get(rota, headers=headers[0])
    assert resposta.status_code == 200 and resposta.content == censurado
    assert resposta.headers['X-SafeMask-Integridade'] == 'verificado'
    assert c.get(rota, headers=headers[1]).status_code == 404
"""


VERIFICAR_APROVACOES = APP_COMUM + """
from app.models.log_auditoria import LogAuditoria
with TestClient(app) as c:
    def login(email):
        r = c.post('/auth/login', json={'email': email, 'senha_hash': SENHA})
        assert r.status_code == 200
        return {'Authorization': 'Bearer ' + r.json()['access_token']}
    quem, decide, externo = login(EMAILS[0]), login('responsavel@empresa.example.com'), login(EMAILS[1])
    with SessionLocal() as db:
        doc = db.query(Documento).one()
        doc_id, digest = doc.doc_id, doc.hash_documento
        nome = Path(doc.caminho_storage).name
        hash_censurado = doc.hash_censurado
        solicitante_id = db.query(Usuario).filter_by(email=EMAILS[0]).one().user_id
        responsavel_id = db.query(Usuario).filter_by(email='responsavel@empresa.example.com').one().user_id
    pedidos = f'/documentos/{doc_id}/solicitacoes-desmascaramento'
    r = c.get(pedidos, headers=decide)
    assert r.status_code == 200
    historico = {item['estado']: item for item in r.json()['solicitacoes']}
    assert set(historico) == {'recusada', 'aprovada'}
    assert all(item['solicitante_id'] == solicitante_id and item['decisor_id'] == responsavel_id
               and item['versao'] == 'original' for item in historico.values())
    sid = historico['aprovada']['solicitacao_id']
    assert historico['recusada']['solicitacao_id'] != sid
    with SessionLocal() as db:
        for estado, acao in [('recusada', 'recusar_desmascaramento'), ('aprovada', 'aprovar_desmascaramento')]:
            id_pedido = historico[estado]['solicitacao_id']
            evento = db.query(LogAuditoria).filter_by(doc_id=doc_id, acao=acao,
                user_id=responsavel_id, detalhe=f'original:{id_pedido}').one()
            assert evento.resultado == 'sucesso'
    assert c.get(pedidos, headers=externo).status_code == 404
    original_url = f'/documentos/{doc_id}/original'
    parcial_url = f'/documentos/{doc_id}/parcial'
    censurado_url = f'/documentos/censurados/{doc_id}/arquivo'
    assert c.get(original_url, headers=decide).status_code == 403
    assert c.get(original_url, headers=externo).status_code == 404
    uploads = Path(os.environ['SAFEMASK_PASTA_UPLOADS'])
    original = uploads/'originais'/f'{digest}.pdf'
    censurado = uploads/'censurados'/nome
    bytes_original, bytes_censurado = original.read_bytes(), censurado.read_bytes()
    assert hashlib.sha256(bytes_original).hexdigest() == digest
    assert hashlib.sha256(bytes_censurado).hexdigest() == hash_censurado
    for url in (original_url, parcial_url):
        r = c.get(url, headers=quem)
        assert r.status_code == 200 and r.content == bytes_original
        assert r.headers['X-SafeMask-Integridade'] == 'verificado'
    # Só a cópia restaurada é alterada. Aprovação não dispensa integridade.
    for caminho, esperado, url in [(original, bytes_original, original_url),
                                  (censurado, bytes_censurado, censurado_url)]:
        try:
            caminho.write_bytes(esperado + b'ALTERACAO FICTICIA')
            r = c.get(url, headers=quem)
            assert r.status_code == 409
            assert b'ALTERACAO FICTICIA' not in r.content
        finally:
            caminho.write_bytes(esperado)
        r = c.get(url, headers=quem)
        assert r.status_code == 200 and r.content == esperado
        assert r.headers['X-SafeMask-Integridade'] == 'verificado'
    r = c.post(f'{pedidos}/{sid}/decisao', headers=quem, json={'acao': 'revogar'})
    assert r.status_code == 200 and r.json()['estado'] == 'revogada'
    for url in (original_url, parcial_url):
        assert c.get(url, headers=quem).status_code == 403
    assert c.get(censurado_url, headers=quem).status_code == 200
    # A revogação tem efeito também após abrir uma nova sessão.
    with SessionLocal() as db:
        evento = db.query(LogAuditoria).filter_by(doc_id=doc_id,
            acao='revogar_desmascaramento', user_id=solicitante_id,
            detalhe=f'original:{sid}').one()
        assert evento.resultado == 'sucesso'
        from app.models.solicitacao_desmascaramento import SolicitacaoDesmascaramento
        assert db.get(SolicitacaoDesmascaramento, sid).estado == 'revogada'
        assert db.get(SolicitacaoDesmascaramento, sid).slot_ativo is None
"""


def rodar(comando, env, *, cwd, ok=True, timeout=90):
    resultado = subprocess.run(
        comando, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
        capture_output=True, timeout=timeout,
    )
    if (resultado.returncode == 0) != ok:
        raise RuntimeError("resultado_inesperado")
    return resultado.stdout


def arquivos(pasta):
    return {
        p.relative_to(pasta).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in pasta.rglob("*") if p.is_file()
    }


def extrair(arquivo, pasta):
    pasta.mkdir(mode=0o700)
    with tarfile.open(arquivo, "r:gz") as tar:
        # O arquivo acabou de ser criado pelo ensaio. Mesmo assim, recusar
        # links, dispositivos e caminhos que não sejam uploads relativos.
        for membro in tar.getmembers():
            nome = Path(membro.name)
            if (
                nome.is_absolute() or not nome.parts or nome.parts[0] != "uploads"
                or ".." in nome.parts or not (membro.isdir() or membro.isreg())
            ):
                raise ValueError("arquivo_invalido")
        tar.extractall(pasta, filter="data")


def ensaiar(base, env, pg_bin, fase):
    def local(comando, *args, **kwargs):
        return rodar([str(pg_bin / comando), *map(str, args)], env, cwd=base, **kwargs)

    def backup(*args, ok=True, alteracoes=None):
        return rodar(
            [sys.executable, str(RAIZ / "scripts" / "backup_coordenado.py"), *map(str, args)],
            {**env, **(alteracoes or {})}, cwd=base, ok=ok,
        )

    cluster, backend = (base / p for p in ("cluster", "backend"))
    backend.mkdir(mode=0o700)
    for pacote in ("app", "scanner"):
        shutil.copytree(RAIZ / "backend" / pacote, backend / pacote,
                        ignore=shutil.ignore_patterns(".env*", "__pycache__", "*.pyc", "safemask-ner"))
    # Porta local dinâmica; qualquer colisão faz pg_ctl falhar e impede o ensaio.
    with socket.socket() as reserva:
        reserva.bind(("127.0.0.1", 0))
        porta = reserva.getsockname()[1]
    senha_banco = secrets.token_urlsafe(36)
    env["PGHOST"] = "127.0.0.1"
    env["PGPORT"] = str(porta)
    env["PGPASSWORD"] = senha_banco
    env["PGUSER"] = "safemask_lab"
    env["PGDATABASE"] = ORIGEM

    def app(codigo, banco, uploads):
        ambiente = {
            **env, "PGDATABASE": banco,
            "DATABASE_URL": f"postgresql+psycopg2://safemask_lab:{quote(senha_banco, safe='')}@127.0.0.1:{porta}/{banco}",
            "SAFEMASK_PASTA_UPLOADS": str(uploads),
            "ENVIRONMENT": "test", "SECRET_KEY": chave,
            "SAFEMASK_MODO_EMPRESA": "false", "AUDITORIA_EXPURGO_INTERVALO_HORAS": "0",
            "SAFEMASK_INTEGRIDADE_ESTRITA": "true",
            "SAFEMASK_EXIGIR_APROVACAO_DESMASCARAMENTO": "true",
            "PYTHONPATH": str(backend),
        }
        return rodar([sys.executable, "-c", codigo], ambiente, cwd=backend)

    fase[0] = "inicializar"
    senha_path = base / "senha-initdb"
    senha_path.write_text(senha_banco + "\n")
    local("initdb", "-D", cluster, "--username=safemask_lab", "--auth=scram-sha-256",
          f"--pwfile={senha_path}", "--locale=C", "--encoding=UTF8")
    senha_path.unlink()
    chave = secrets.token_urlsafe(48)
    try:
        local("pg_ctl", "-D", cluster, "-l", base / "pg.log", "-w", "-t", "30", "-o",
              shlex.join(["-h", "127.0.0.1", "-c", "unix_socket_directories=", "-p", str(porta)]), "start")
        fase[0] = "semear"
        local("createdb", ORIGEM)
        uploads, destino = base / "uploads", base / "backups"
        app(SEMEAR, ORIGEM, uploads)
        fase[0] = "semear_aprovacoes"
        app(SEMEAR_APROVACOES, ORIGEM, uploads)
        fase[0] = "validar_migracoes_origem"
        app(VALIDAR_MIGRACOES, ORIGEM, uploads)
        # Snapshot de todas as tabelas, sem expor linhas ou hashes na saída.
        antes = json.loads(app(SNAPSHOT, ORIGEM, uploads))
        midia = arquivos(uploads)
        if antes["documentos"]["linhas"] != 1 or len(midia) != 2:
            raise RuntimeError("cenario_incompleto")

        fase[0] = "backup"
        criar = ["criar", "--uploads", uploads, "--destino", destino]
        backup(*criar, ok=False)
        if destino.exists():
            raise RuntimeError("backup_sem_pausa")
        backup(*criar, "--confirmar-pausa-escritas",
               alteracoes={"PGDATABASE": "safemask_ensaio_inexistente"}, ok=False)
        if destino.exists() and list(destino.iterdir()):
            raise RuntimeError("backup_incompleto")
        # A única API do cenário já foi encerrada; não há escritores ativos.
        backup(*criar, "--confirmar-pausa-escritas")
        monitor = ["monitorar", "--destino", destino, "--max-horas", "26"]
        backup(*monitor)
        pasta, = destino.iterdir()
        manifesto_path = pasta / "manifesto.json"
        original = manifesto_path.read_bytes()
        for campo, valor in (
            ("versao", True),
            ("criado_utc", (datetime.now(UTC) - timedelta(days=2)).isoformat()),
        ):
            manifesto = json.loads(original)
            manifesto[campo] = valor
            manifesto_path.write_text(json.dumps(manifesto))
            backup(*monitor, ok=False)
        manifesto_path.write_bytes(original)
        backup(*monitor)
        if any((p.stat().st_mode & 0o077) != 0 for p in [pasta, *pasta.iterdir()]):
            raise RuntimeError("backup_nao_privado")

        fase[0] = "restaurar"
        local("createdb", RESTAURADO)
        local("pg_restore", "--no-password", "--exit-on-error", "--dbname", RESTAURADO, pasta / "banco.dump")
        restauracao = base / "restauracao"
        extrair(pasta / "uploads.tar.gz", restauracao)
        uploads_restaurados = restauracao / "uploads"
        depois = json.loads(app(SNAPSHOT, RESTAURADO, uploads_restaurados))
        if antes != depois or midia != arquivos(uploads_restaurados):
            raise RuntimeError("restauracao_divergente")

        fase[0] = "validar_migracoes_restauradas"
        app(VALIDAR_MIGRACOES, RESTAURADO, uploads_restaurados)
        # Não permitir que um caminho absoluto antigo esconda falha do restore.
        uploads.rename(base / "uploads-origem-isolada")
        fase[0] = "validar_api"
        app(VERIFICAR, RESTAURADO, uploads_restaurados)
        fase[0] = "validar_aprovacoes_restauradas"
        app(VERIFICAR_APROVACOES, RESTAURADO, uploads_restaurados)
        return {
            "tabelas": len(antes), "linhas": sum(v["linhas"] for v in antes.values()),
            "documentos": antes["documentos"]["linhas"], "arquivos": len(midia),
            "login_restaurado": True, "isolamento_verificado": True, "falhas_verificadas": True,
            "migracoes_integridade_aprovacao_restauradas": True,
            "hashes_confiaveis_restaurados": True, "adulteracao_restaurada_recusada": True,
            "solicitacoes_restauradas": antes["solicitacao_desmascaramento"]["linhas"],
            "decisao_recusada_restaurada": True, "aprovacao_restaurada": True,
            "revogacao_verificada": True,
        }
    finally:
        # Nunca parar servidores externos: -D identifica só o cluster novo.
        if (cluster / "postmaster.pid").exists():
            local("pg_ctl", "-D", cluster, "-m", "fast", "-w", "-t", "30", "stop")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", type=Path, help="diretório dos binários PostgreSQL server/client")
    args = parser.parse_args()
    fase = ["preparar"]
    os.umask(0o077)
    try:
        # Pasta privada e descartável. Nenhuma variável PG*, URL,
        # token, proxy, .pgpass ou configuração de produção é propagada.
        with tempfile.TemporaryDirectory(prefix="safemask-pg-", dir="/tmp") as dir_temp:
            base = Path(dir_temp)
            pg_bin = args.pg_bin.resolve() if args.pg_bin else Path(shutil.which("initdb") or "").parent
            if not all((pg_bin / p).is_file() for p in ("initdb", "pg_ctl", "createdb", "pg_dump", "pg_restore")):
                raise ValueError("binarios_indisponiveis")
            env = {chave: os.environ[chave] for chave in ("LD_LIBRARY_PATH",) if chave in os.environ}
            env.update({"PATH": str(pg_bin) + os.pathsep + os.defpath, "HOME": str(base), "LANG": "C.UTF-8"})
            resultado = ensaiar(base, env, pg_bin, fase)
    except Exception:
        print(json.dumps({"evento": "ensaio_backup", "resultado": "falha", "fase": fase[0]}))
        return 1
    print(json.dumps({"evento": "ensaio_backup", "resultado": "sucesso", **resultado}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
