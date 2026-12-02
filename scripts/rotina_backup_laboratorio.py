"""Agendamento local do ensaio isolado, nunca de um banco de produção."""
import argparse
import fcntl
import json
import math
import os
import stat
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

MARCADOR = "habilitado"
STATUS = "ultima-execucao.json"
ENSAIO = Path(__file__).resolve().with_name("ensaio_backup_postgresql.py")


class FalhaRotina(Exception):
    pass


def _privado(info, tipo):
    return tipo(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077 == 0


def _ler_privado(pasta, nome, limite):
    # Sem links nem permissões a terceiros; ler o próprio descritor.
    fd = os.open(pasta / nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as arquivo:
        info = os.fstat(arquivo.fileno())
        if not _privado(info, stat.S_ISREG) or info.st_nlink != 1 or info.st_size > limite:
            raise ValueError("arquivo_invalido")
        return arquivo.read(limite + 1)


def _habilitado(pasta):
    try:
        return (_privado(pasta.lstat(), stat.S_ISDIR)
                and _ler_privado(pasta, MARCADOR, 64) == b"somente-laboratorio\n")
    except (OSError, ValueError):
        return False


def _gravar(pasta, resultado):
    dados = {"versao": 1, "resultado": resultado, "instante_utc": datetime.now(UTC).isoformat()}
    temporario = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=pasta, delete=False) as arquivo:
            temporario = Path(arquivo.name)
            json.dump(dados, arquivo)
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(temporario, pasta / STATUS)
    finally:
        if temporario is not None:
            temporario.unlink(missing_ok=True)


def executar(args):
    # A trava serializa a execução local; falha não deve substituir estado
    # de outra tentativa ainda em curso.
    fd = os.open(args.estado / "rotina.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as trava:
        info = os.fstat(trava.fileno())
        if not _privado(info, stat.S_ISREG) or info.st_nlink != 1:
            raise FalhaRotina("trava_invalida")
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise FalhaRotina("ocupado") from None
        _gravar(args.estado, "em_execucao")
        try:
            comando = [sys.executable, str(ENSAIO)]
            if args.pg_bin is not None:
                comando.extend(["--pg-bin", str(args.pg_bin)])
            # O script fixo cria seu próprio cluster efêmero, descarta variáveis
            # de conexão e encerra todos os escritores antes da cópia. Não há
            # caminho para chamar backup_coordenado contra configuração real.
            resultado = subprocess.run(comando, stdin=subprocess.DEVNULL, capture_output=True)
            resposta = json.loads(resultado.stdout)
            if resultado.returncode != 0 or resposta.get("evento") != "ensaio_backup" or resposta.get("resultado") != "sucesso":
                raise ValueError("ensaio_falhou")
            _gravar(args.estado, "sucesso")
        except (OSError, ValueError, TypeError, AttributeError):
            _gravar(args.estado, "falha")
            raise FalhaRotina("ensaio_falhou") from None


def monitorar(args):
    if not math.isfinite(args.max_horas) or args.max_horas <= 0:
        raise FalhaRotina("idade_invalida")
    try:
        dados = json.loads(_ler_privado(args.estado, STATUS, 1024))
        if set(dados) != {"versao", "resultado", "instante_utc"} or type(dados["versao"]) is not int or dados["versao"] != 1:
            raise ValueError("status_invalido")
        instante = datetime.fromisoformat(dados["instante_utc"])
        if instante.tzinfo is None:
            raise ValueError("status_invalido")
        idade = (datetime.now(UTC) - instante).total_seconds() / 3600
        if dados["resultado"] != "sucesso" or not 0 <= idade <= args.max_horas:
            raise ValueError("sucesso_ausente")
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        raise FalhaRotina("sucesso_recente_ausente") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    comandos = parser.add_subparsers(dest="operacao", required=True)
    p = comandos.add_parser("executar")
    p.add_argument("--estado", type=Path, required=True)
    p.add_argument("--pg-bin", type=Path)
    p = comandos.add_parser("monitorar")
    p.add_argument("--estado", type=Path, required=True)
    p.add_argument("--max-horas", default=26, type=float)
    args = parser.parse_args()
    os.umask(0o077)
    saida = {"evento": "rotina_backup_laboratorio", "operacao": args.operacao}
    try:
        if not _habilitado(args.estado):
            raise FalhaRotina("desabilitado")
        if args.operacao == "executar":
            executar(args)
        else:
            monitorar(args)
    except FalhaRotina as erro:
        saida.update(resultado="falha", motivo=str(erro))
    except Exception:
        # Não expor caminhos privados, exceções ou as saídas do subprocesso.
        saida.update(resultado="falha", motivo="erro_local")
    else:
        saida["resultado"] = "sucesso"
    print(json.dumps(saida))
    return int(saida["resultado"] != "sucesso")


if __name__ == "__main__":
    raise SystemExit(main())
