"""Testa o comando agendado em cluster PostgreSQL e volume sintéticos descartáveis.

Não aceita DSN, caminho de uploads ou configuração da instalação e não instala
timers. O processo principal nunca importa app.database. Requer binários
PostgreSQL locais e dependências do backend.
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
import tempfile
from contextlib import closing
from pathlib import Path
from urllib.parse import quote

RAIZ = Path(__file__).resolve().parents[1]
BANCO = "safemask_expurgo_lab"

SEMEAR = """
import hashlib, json, os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from app.database import Base, SessionLocal, engine
from app.core.comprovante import gerar_pdf
from app.models.cargo import Cargo
from app.models.documentos import Documento
from app.models.equipe import Equipe
from app.models.organizacao import Organizacao
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe
from app.models.log_auditoria import LogAuditoria

Base.metadata.create_all(bind=engine)
uploads = Path(os.environ["SAFEMASK_PASTA_UPLOADS"])
for pasta in ("originais", "censurados"):
    (uploads / pasta).mkdir(parents=True)
agora = datetime.now(UTC).replace(tzinfo=None)
with SessionLocal() as db:
    cargo = Cargo(nome="lider", nivel=3)
    orgs = [Organizacao(nome=f"Empresa fictícia {i}") for i in range(2)]
    db.add_all([cargo, *orgs])
    db.flush()
    pessoas = [Usuario(nome="Líder fictício", email=f"lider{i}@example.invalid",
                       senha_hash="ficticio", organizacao_id=o.organizacao_id)
               for i, o in enumerate(orgs)]
    equipes = [Equipe(nome="Equipe fictícia", organizacao_id=o.organizacao_id) for o in orgs]
    db.add_all(pessoas + equipes)
    db.flush()
    vinculos = [UsuarioEquipe(user_id=u.user_id, team_id=e.team_id, cargo_id=cargo.cargo_id)
                for u, e in zip(pessoas, equipes)]
    db.add_all(vinculos)
    db.flush()
    resultado = {"operador": pessoas[0].user_id}
    def criar(chave, vinculo, pdf, estado):
        original = gerar_pdf(f"PDF fictício {pdf}", [("Teste", ["Sem dados reais"])], "Laboratório")
        tarja = gerar_pdf(f"Tarja fictícia {pdf}", [], "Laboratório")
        digest = hashlib.sha256(original).hexdigest()
        nome = f"{digest}_tarjado.pdf"
        (uploads / "originais" / f"{digest}.pdf").write_bytes(original)
        caminho = uploads / "censurados" / nome
        caminho.write_bytes(tarja)
        doc = Documento(user_team_id=vinculo.user_team_id, nome_original="ensaio.pdf",
                        extensao="pdf", tamanho_bytes=len(original), nivel_seguranca=1,
                        chave_criptografica="ficticia", hash_documento=digest,
                        caminho_storage=str(caminho), ativo=estado == "ativo",
                        status_processamento="CONCLUIDO")
        if estado in ("vencido", "futuro"):
            doc.excluido_em = agora - timedelta(days=40 if estado == "vencido" else 5)
            doc.expurgo_em = doc.excluido_em + timedelta(days=30)
        db.add(doc)
        db.flush()
        resultado[chave] = {"id": doc.doc_id, "digest": digest}
        db.add(LogAuditoria(user_id=vinculo.user_id, doc_id=doc.doc_id,
                            acao="upload_documento", ip_origem="127.0.0.1", team_id=vinculo.team_id))
    criar("solo", vinculos[0], "solo", "vencido")
    criar("compartilhado", vinculos[0], "compartilhado", "vencido")
    criar("copia", vinculos[1], "compartilhado", "ativo")
    criar("futuro", vinculos[0], "futuro", "futuro")
    criar("externo", vinculos[1], "externo", "vencido")
    criar("legado", vinculos[0], "legado", "legado")
    db.commit()
print(json.dumps(resultado))
"""


def rodar(comando, env, cwd, esperado=0):
    resultado = subprocess.run(comando, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=60)
    if resultado.returncode != esperado:
        raise RuntimeError(f"codigo_{resultado.returncode}_esperado_{esperado}")
    return resultado.stdout


def arquivos(uploads):
    return {
        p.relative_to(uploads).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in uploads.rglob("*") if p.is_file()
    }


def conferir(condicao, etapa):
    if not condicao:
        raise RuntimeError(etapa)


def ensaiar(base, pg_bin, fase):
    # Sem PG*, DATABASE_URL, .pgpass, tokens, proxies ou .env externos.
    env = {k: os.environ[k] for k in ("LD_LIBRARY_PATH",) if k in os.environ}
    env.update(PATH=str(pg_bin) + os.pathsep + os.defpath, HOME=str(base), LANG="C.UTF-8")
    os.environ.update(env)
    backend, cluster, uploads = (base / p for p in ("backend", "cluster", "uploads"))
    shutil.copytree(RAIZ / "backend" / "app", backend / "app",
                    ignore=shutil.ignore_patterns(".env*", "__pycache__", "*.pyc"))
    # Bloqueia dotenv inclusive se houver .env fora do diretório privado;
    # mantém a invocação -m exatamente igual à unidade de exemplo.
    (backend / "sitecustomize.py").write_text(
        "import dotenv\ndotenv.load_dotenv = lambda *a, **kw: False\n"
    )
    with socket.socket() as reserva:
        reserva.bind(("127.0.0.1", 0))
        porta = reserva.getsockname()[1]
    senha = secrets.token_urlsafe(36)
    env.update(PGHOST="127.0.0.1", PGPORT=str(porta), PGPASSWORD=senha, PGUSER="safemask_lab",
               PGDATABASE=BANCO)
    ambiente = {**env, "DATABASE_URL": f"postgresql://safemask_lab:{quote(senha, safe='')}@127.0.0.1:{porta}/{BANCO}",
                "SAFEMASK_PASTA_UPLOADS": str(uploads), "ENVIRONMENT": "test",
                "SECRET_KEY": secrets.token_urlsafe(48), "SAFEMASK_RETENCAO_DOCUMENTOS_DIAS": "30",
                "SAFEMASK_MODO_EMPRESA": "false", "AUDITORIA_EXPURGO_INTERVALO_HORAS": "0",
                "PYTHONPATH": str(backend)}

    def local(binario, *args):
        return rodar([str(pg_bin / binario), *map(str, args)], env, base)

    fase[0] = "inicializar"
    senha_path = base / "senha-initdb"
    senha_path.write_text(senha + "\n")
    local("initdb", "-D", cluster, "--username=safemask_lab", "--auth=scram-sha-256",
          f"--pwfile={senha_path}", "--locale=C", "--encoding=UTF8")
    senha_path.unlink()
    try:
        local("pg_ctl", "-D", cluster, "-l", base / "pg.log", "-w", "-t", "30", "-o",
              shlex.join(["-h", "127.0.0.1", "-c", "unix_socket_directories=", "-p", str(porta)]), "start")
        local("createdb", BANCO)
        fase[0] = "semear"
        dados = json.loads(rodar([sys.executable, "-c", SEMEAR], ambiente, backend))
        ambiente["SAFEMASK_EXPURGO_OPERADOR_ID"] = str(dados["operador"])
        # A execução em teste usa exatamente os argumentos do serviço
        # versionado, apenas substituindo o interpretador da instalação.
        modelo = RAIZ / "scripts" / "expurgo" / "safemask-expurgo-documentos.service.example"
        linha, = [item for item in modelo.read_text().splitlines() if item.startswith("ExecStart=")]
        argv = shlex.split(linha.removeprefix("ExecStart="))[1:]
        conferir(argv == ["-m", "app.tarefas.expurgar_documentos", "--agendado", "--limite", "100"],
                 "template_execstart")

        def tarefa(*args, esperado=0, agendado=True, aplicar=True):
            variaveis = dict(ambiente)
            if agendado:
                variaveis["SAFEMASK_EXPURGO_AGENDADO"] = "true"
            if aplicar:
                variaveis["SAFEMASK_EXPURGO_DOCUMENTOS"] = "true"
            saida = rodar([sys.executable, *argv, *args], variaveis, backend, esperado)
            return json.loads(saida.strip().splitlines()[-1]) if esperado != 2 else None

        # Conexões com o banco do laboratório só; não consultar variáveis externas.
        import psycopg2

        def conectar():
            conn = psycopg2.connect(host="127.0.0.1", port=porta, user="safemask_lab",
                                    password=senha, dbname=BANCO, connect_timeout=5)
            conn.autocommit = True
            return conn

        def snapshot():
            with closing(conectar()) as conn, conn.cursor() as cur:
                cur.execute("SELECT doc_id, ativo FROM documentos ORDER BY doc_id")
                docs = dict(cur.fetchall())
                cur.execute("SELECT log_id, acao, doc_id, resultado, detalhe FROM log_auditoria ORDER BY log_id")
                audit = cur.fetchall()
            return docs, audit, arquivos(uploads)

        def id_doc(chave):
            return dados[chave]["id"]

        antes = snapshot()
        conferir(len(antes[0]) == 6 and len(antes[1]) == 6 and len(antes[2]) == 10, "cenario_incompleto")
        relatorio = {}
        fase[0] = "guardas_e_simulacao"
        tarefa(esperado=2, agendado=False)
        conferir(snapshot() == antes, "guardas_mutaram")
        relatorio["configuracao_recusada"] = True
        sim = tarefa()
        conferir(sim["modo"] == "simulacao" and sim["elegiveis"] == 2 and sim["selecionados"] == 2
                 and not sim["documentos_excluidos"] and snapshot() == antes, "simulacao")
        relatorio["simulacao_sem_alteracoes"] = True
        tarefa("--executar", esperado=2, aplicar=False)
        conferir(snapshot() == antes, "guarda_aplicacao")
        relatorio["execucao_sem_guarda_recusada"] = True

        fase[0] = "trava_documento_e_referencia_compartilhada"
        with closing(conectar()) as conn, conn.cursor() as cur:
            # Mesmo namespace de advisory lock da fila; sessão externa simula
            # outro worker/administrador mantendo o documento ocupado.
            cur.execute("SELECT pg_advisory_lock(%s, %s)", (0x534D464C, id_doc("solo")))
            r = tarefa("--executar", esperado=1)
            conferir(r["ocupados"] == 1 and r["documentos_excluidos"] == 1
                     and r["compartilhados"] == 1 and r["arquivos_apagados"] == 0, "trava_documento")
            docs, _, midia = snapshot()
            conferir(docs == {k: v for k, v in antes[0].items() if k != id_doc("compartilhado")}
                     and docs[id_doc("copia")] and midia == antes[2], "referencia_compartilhada")
        relatorio.update(trava_documento=True, referencia_outra_organizacao=True)

        fase[0] = "trava_armazenamento"
        depois_compartilhado = snapshot()
        with closing(conectar()) as conn, conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_lock_shared(%s)", (743102144145,))
            r = tarefa("--executar", esperado=1)
            conferir(r["ocupados"] == 1 and r["documentos_excluidos"] == 0
                     and snapshot() == depois_compartilhado, "trava_armazenamento")
        relatorio["trava_armazenamento"] = True

        fase[0] = "expurgar"
        r = tarefa("--executar")
        conferir(r["documentos_excluidos"] == 1 and r["arquivos_apagados"] == 2, "expurgo_concluido")
        depois = snapshot()
        ids_removidos = {id_doc("solo"), id_doc("compartilhado")}
        conferir(depois[0] == {k: v for k, v in antes[0].items() if k not in ids_removidos}
                 and depois[2] == {k: v for k, v in antes[2].items()
                                  if dados["solo"]["digest"] not in k}, "escopo_final")
        relatorio["expurgo_concluido"] = True

        fase[0] = "auditoria_e_retry"
        # Logs de upload anteriores continuam preservados, sem FK nos dois
        # documentos removidos; início/fim de cada expurgo em sucesso.
        upload = [evento for evento in depois[1] if evento[1] == "upload_documento"]
        inicio = [evento for evento in depois[1] if evento[1] == "iniciar_expurgo_documento"]
        final = [evento for evento in depois[1] if evento[1] == "expurgar_documento"]
        conferir(len(upload) == 6 and sum(evento[2] is None for evento in upload) == 2
                 and len(inicio) == len(final) == 2
                 and all(evento[2] is None and evento[3] == "sucesso" for evento in inicio + final)
                 and {evento[4].split(";")[0] for evento in final} == {f"registro:{i}" for i in ids_removidos},
                 "auditoria")
        relatorio["auditoria_preservada"] = True
        r = tarefa("--executar")
        conferir(r["elegiveis"] == 0 and r["documentos_excluidos"] == 0
                 and snapshot() == depois, "retry_idempotente")
        relatorio["retry_idempotente"] = True
        with closing(conectar()) as conn, conn.cursor() as cur:
            cur.execute("SHOW server_version_num")
            relatorio["postgresql_version_num"] = cur.fetchone()[0]
        return relatorio
    finally:
        # -D designa exclusivamente o cluster criado pelo próprio ensaio.
        if (cluster / "postmaster.pid").exists():
            local("pg_ctl", "-D", cluster, "-m", "fast", "-w", "-t", "30", "stop")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", type=Path, help="Diretório PostgreSQL server/client")
    args = parser.parse_args()
    fase = ["preparar"]
    os.umask(0o077)
    try:
        pg_bin = args.pg_bin.resolve() if args.pg_bin else Path(shutil.which("initdb") or "").parent
        if not all((pg_bin / p).is_file() for p in ("initdb", "pg_ctl", "createdb", "postgres")):
            raise ValueError("binarios_indisponiveis")
        # libpq também lê variáveis no processo do orquestrador (inclusive
        # PGHOSTADDR/PGSERVICE). Eliminar todas antes de importar psycopg2.
        seguro = {k: os.environ[k] for k in ("LD_LIBRARY_PATH",) if k in os.environ}
        os.environ.clear()
        os.environ.update(seguro)
        with tempfile.TemporaryDirectory(prefix="safemask-expurgo-pg-", dir="/tmp") as temp:
            resultado = ensaiar(Path(temp), pg_bin, fase)
    except Exception:
        # Não expor configurações, conexões, credenciais ou caminhos locais.
        print(f"Ensaio de expurgo interrompido na fase {fase[0]}.", file=sys.stderr)
        return 1
    print(json.dumps({"evento": "ensaio_expurgo", "resultado": "sucesso", **resultado}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
