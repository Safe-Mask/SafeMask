"""Ensaio de replicação PostgreSQL e promoção controlada, só com dados fictícios.

Usa dois clusters novos e portas loopback, sem a configuração da instalação.
Não configura HA em produção, não aceita bancos/arquivos externos e não inicia
serviços do sistema. Requer binários PostgreSQL da mesma versão e dependências
de desenvolvimento do backend. A saída JSON não contém dados nem credenciais.
"""
import argparse
import json
import os
import secrets
import shlex
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

from ensaio_backup_postgresql import RAIZ, SEMEAR, SNAPSHOT, VERIFICAR, arquivos, rodar

BANCO = "safemask_failover_lab"
USUARIO = "safemask_lab"


def porta_disponivel():
    with socket.socket() as reserva:
        reserva.bind(("127.0.0.1", 0))
        return reserva.getsockname()[1]


def aguardar(condicao, timeout=20):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if condicao():
            return
        time.sleep(0.1)
    raise RuntimeError("espera_excedida")


def exigir(condicao):
    if not condicao:
        raise RuntimeError("cenario_divergente")


def ensaiar(base, env, pg_bin, fase):
    primario, replica = base / "primario", base / "replica"
    backend = base / "backend"
    backend.mkdir(mode=0o700)
    for pacote in ("app", "scanner"):
        shutil.copytree(RAIZ / "backend" / pacote, backend / pacote,
                        ignore=shutil.ignore_patterns(".env*", "__pycache__", "*.pyc", "safemask-ner"))

    # Ambas as portas são locais e novas. Se houver colisão, a criação
    # do servidor falha; nunca prosseguir usando um serviço preexistente.
    porta_primario, porta_replica = porta_disponivel(), porta_disponivel()
    while porta_primario == porta_replica:
        porta_replica = porta_disponivel()
    senha, chave = secrets.token_urlsafe(36), secrets.token_urlsafe(48)
    env.update({"PGHOST": "127.0.0.1", "PGUSER": USUARIO, "PGPASSWORD": senha,
                "PGDATABASE": BANCO, "PGCONNECT_TIMEOUT": "5"})

    def local(porta, comando, *args, timeout=90):
        return rodar([str(pg_bin / comando), *map(str, args)],
                     {**env, "PGPORT": str(porta)}, cwd=base, timeout=timeout)

    def sql(porta, consulta):
        return local(porta, "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1",
                     "--no-password", "-c", consulta).decode().strip()

    def api(porta, codigo, uploads):
        # APP_COMUM (helper) desativa dotenv antes de importar o backend.
        ambiente = {
            **env, "PGPORT": str(porta),
            "DATABASE_URL": f"postgresql+psycopg2://{USUARIO}:{quote(senha, safe='')}@127.0.0.1:{porta}/{BANCO}",
            "SAFEMASK_PASTA_UPLOADS": str(uploads), "ENVIRONMENT": "test",
            "SECRET_KEY": chave, "SAFEMASK_MODO_EMPRESA": "false",
            "AUDITORIA_EXPURGO_INTERVALO_HORAS": "0", "PYTHONPATH": str(backend),
        }
        return rodar([sys.executable, "-c", codigo], ambiente, cwd=backend)

    def iniciar(data, porta, nome):
        opcoes = shlex.join(["-h", "127.0.0.1", "-p", str(porta), "-c", "unix_socket_directories="])
        local(porta, "pg_ctl", "-D", data, "-l", base / nome, "-w", "-t", "25", "-o", opcoes, "start")

    def parar(data, porta):
        if (data / "postmaster.pid").exists():
            try:
                local(porta, "pg_ctl", "-D", data, "-m", "fast", "-w", "-t", "25", "stop")
            except Exception:
                # Só o cluster novo do laboratório pode ser parado aqui.
                if (data / "postmaster.pid").exists():
                    local(porta, "pg_ctl", "-D", data, "-m", "immediate", "-w", "-t", "25", "stop")
        exigir(not (data / "postmaster.pid").exists())

    fase[0] = "inicializar"
    senha_path = base / "senha-initdb"
    senha_path.write_text(senha + "\n")
    local(porta_primario, "initdb", "-D", primario, "--username=" + USUARIO,
          "--auth=scram-sha-256", f"--pwfile={senha_path}", "--locale=C", "--encoding=UTF8")
    senha_path.unlink()
    try:
        iniciar(primario, porta_primario, "primario.log")
        local(porta_primario, "createdb", "--no-password", "--maintenance-db=postgres", BANCO)
        fase[0] = "semear"
        uploads_primario, uploads_replica = base / "uploads-primario", base / "uploads-replica"
        api(porta_primario, SEMEAR, uploads_primario)
        fase[0] = "replicar"
        local(porta_primario, "pg_basebackup", "--no-password", "-D", replica,
              "--wal-method=stream", "--checkpoint=fast", "--write-recovery-conf")
        iniciar(replica, porta_replica, "replica.log")
        exigir(sql(porta_replica, "SELECT pg_is_in_recovery()") == "t")
        aguardar(lambda: sql(porta_primario,
                            "SELECT count(*) FROM pg_stat_replication WHERE state='streaming'") == "1")

        fase[0] = "validar_wal"
        # Gravações de auditoria APÓS o base backup comprovam streaming,
        # não apenas a igualdade dos dados da cópia inicial.
        inicial = int(sql(porta_primario, "SELECT count(*) FROM log_auditoria"))
        api(porta_primario, VERIFICAR, uploads_primario)
        replicado = int(sql(porta_primario, "SELECT count(*) FROM log_auditoria"))
        exigir(replicado > inicial)
        lsn = sql(porta_primario, "SELECT pg_current_wal_flush_lsn()")
        aguardar(lambda: sql(porta_replica,
                            f"SELECT pg_last_wal_replay_lsn() >= '{lsn}'") == "t")

        # Os PDFs NÃO fazem parte do WAL. Copiar offline apenas com a API
        # do laboratório encerrada é premissa do ensaio, não storage HA.
        shutil.copytree(uploads_primario, uploads_replica)
        midia = arquivos(uploads_primario)
        exigir(len(midia) == 2 and midia == arquivos(uploads_replica))
        antes = json.loads(api(porta_primario, SNAPSHOT, uploads_primario))
        exigir(antes["documentos"]["linhas"] == 1)
        exigir(antes == json.loads(api(porta_replica, SNAPSHOT, uploads_replica)))

        fase[0] = "promover"
        t0 = time.monotonic()
        # Primeiro encerrar o primário; não simular partição de rede nem
        # promover enquanto os dois bancos ainda podem aceitar gravações.
        parar(primario, porta_primario)
        local(porta_replica, "pg_ctl", "-D", replica, "-w", "-t", "25", "promote")
        aguardar(lambda: sql(porta_replica, "SELECT NOT pg_is_in_recovery()") == "t")
        tempo_banco = time.monotonic() - t0
        exigir(antes == json.loads(api(porta_replica, SNAPSHOT, uploads_replica)))

        fase[0] = "validar_api_reconfigurada"
        api(porta_replica, VERIFICAR, uploads_replica)
        tempo_api = time.monotonic() - t0
        promovido = int(sql(porta_replica, "SELECT count(*) FROM log_auditoria"))
        exigir(promovido > replicado)
        resultado = {
            "replicacao_streaming": True, "tabelas": len(antes),
            "linhas": sum(t["linhas"] for t in antes.values()),
            "documentos": antes["documentos"]["linhas"], "arquivos": len(midia),
            "auditoria_inicial": inicial, "auditoria_replica": replicado,
            "auditoria_promovido": promovido, "promocao_controlada": True,
            "api_reconfigurada_validada": True, "perda_comparada": 0,
            "virada_banco_segundos": round(tempo_banco, 3),
            "validacao_api_segundos": round(tempo_api, 3),
        }
    finally:
        # Tentar parar ambos os clusters mesmo se a primeira parada falhar.
        try:
            parar(replica, porta_replica)
        finally:
            parar(primario, porta_primario)
    return resultado


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", type=Path, help="diretório dos binários PostgreSQL server/client")
    args = parser.parse_args()
    fase = ["preparar"]
    os.umask(0o077)
    try:
        pg_bin = args.pg_bin.resolve() if args.pg_bin else Path(shutil.which("initdb") or "").parent
        if not all((pg_bin / p).is_file() for p in ("initdb", "pg_ctl", "createdb", "psql", "pg_basebackup")):
            raise ValueError("binarios_indisponiveis")
        # Rejeitar ambiente de produção por construção: nem variáveis PG*,
        # URLs, credenciais, proxies, .pgpass nem configurações são herdados.
        with tempfile.TemporaryDirectory(prefix="safemask-ha-", dir="/tmp") as temp:
            base = Path(temp)
            env = {chave: os.environ[chave] for chave in ("LD_LIBRARY_PATH",) if chave in os.environ}
            env.update({"PATH": str(pg_bin) + os.pathsep + os.defpath, "HOME": str(base), "LANG": "C.UTF-8"})
            resultado = ensaiar(base, env, pg_bin, fase)
        exigir(not base.exists())
    except Exception:
        print(json.dumps({"evento": "ensaio_failover", "resultado": "falha", "fase": fase[0]}))
        return 1
    print(json.dumps({"evento": "ensaio_failover", "resultado": "sucesso",
                      "limpeza_confirmada": True, **resultado}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
