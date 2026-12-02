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
from app.models.log_auditoria import LogAuditoria
with TestClient(app) as c:
    for email in EMAILS:
        resposta = c.post('/auth/cadastro', json={
            'nome': 'Usuário fictício', 'email': email, 'senha_hash': SENHA})
        assert resposta.status_code == 201
    original = gerar_pdf('Original fictício', [('Teste', ['Somente laboratório'])], 'SafeMask')
    censurado = gerar_pdf('Censurado fictício', [('Teste', ['Tarja fictícia'])], 'SafeMask')
    digest = hashlib.sha256(original).hexdigest()
    uploads = Path(os.environ['SAFEMASK_PASTA_UPLOADS'])
    (uploads/'originais'/f'{digest}.pdf').write_bytes(original)
    nome = f'{digest}_tarjado.pdf'
    (uploads/'censurados'/nome).write_bytes(censurado)
    with SessionLocal() as db:
        usuario = db.query(Usuario).filter_by(email=EMAILS[0]).one()
        vinculo = db.query(UsuarioEquipe).filter_by(user_id=usuario.user_id).one()
        doc = Documento(user_team_id=vinculo.user_team_id, nome_original='ensaio.pdf',
            extensao='pdf', tamanho_bytes=len(original), nivel_seguranca=1,
            chave_criptografica='ficticia', hash_documento=digest,
            caminho_storage=nome, status_processamento='CONCLUIDO', cpf_censurados=0)
        db.add(doc)
        db.flush()
        db.add(LogAuditoria(user_id=usuario.user_id, doc_id=doc.doc_id,
            acao='upload_documento', ip_origem='127.0.0.1'))
        db.commit()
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
        doc_id, nome, digest = doc.doc_id, doc.caminho_storage, doc.hash_documento
    uploads = Path(os.environ['SAFEMASK_PASTA_UPLOADS'])
    original = (uploads/'originais'/f'{digest}.pdf').read_bytes()
    assert hashlib.sha256(original).hexdigest() == digest
    censurado = (uploads/'censurados'/nome).read_bytes()
    rota = f'/documentos/censurados/{doc_id}/arquivo'
    resposta = c.get(rota, headers=headers[0])
    assert resposta.status_code == 200 and resposta.content == censurado
    assert c.get(rota, headers=headers[1]).status_code == 404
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

        fase[0] = "validar_api"
        app(VERIFICAR, RESTAURADO, uploads_restaurados)
        return {
            "tabelas": len(antes), "linhas": sum(v["linhas"] for v in antes.values()),
            "documentos": antes["documentos"]["linhas"], "arquivos": len(midia),
            "login_restaurado": True, "isolamento_verificado": True, "falhas_verificadas": True,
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
