"""Backup coordenado de PostgreSQL e uploads (#154, #156, #118).

O operador deve suspender escritores e aguardar a fila. O comando não para
serviços, não agenda rotinas, não envia dados e não restaura nem apaga backups.
"""
import argparse
import hashlib
import json
import math
import os
import stat
import subprocess
import tarfile
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

ARQUIVOS = ("banco.dump", "uploads.tar.gz")


def _sha256(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def _pasta_privada(caminho: Path) -> Path:
    if caminho.is_symlink():
        raise ValueError("destino_invalido")
    caminho.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not caminho.is_dir() or stat.S_IMODE(caminho.stat().st_mode) & 0o077:
        raise ValueError("destino_nao_privado")
    return caminho.resolve()


def _empacotar(origem: Path, destino: Path) -> None:
    with tarfile.open(destino, "w:gz", dereference=False) as arquivo:
        for pasta, dirs, files in os.walk(origem, followlinks=False, onerror=lambda e: (_ for _ in ()).throw(e)):
            for item in [Path(pasta), *(Path(pasta) / n for n in files)]:
                info = item.lstat()
                if not stat.S_ISDIR(info.st_mode) and not (stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
                    raise ValueError("arquivo_nao_regular")
                arquivo.add(item, arcname=str(Path("uploads") / item.relative_to(origem)), recursive=False)
            for nome in dirs:
                if not stat.S_ISDIR((Path(pasta) / nome).lstat().st_mode):
                    raise ValueError("diretorio_nao_regular")


def _metadados(caminho: Path) -> dict:
    if caminho.is_symlink() or not caminho.is_file() or caminho.stat().st_size == 0:
        raise ValueError("artefato_invalido")
    return {"bytes": caminho.stat().st_size, "sha256": _sha256(caminho)}


def criar(args) -> str:
    if not args.confirmar_pausa_escritas:
        raise ValueError("pausa_escritas_nao_confirmada")
    if args.timeout_segundos <= 0:
        raise ValueError("timeout_invalido")
    if not all(os.getenv(chave) for chave in ("PGHOST", "PGDATABASE", "PGUSER")):
        raise ValueError("conexao_postgresql_nao_configurada")
    origem = args.uploads
    if origem.is_symlink() or not origem.is_dir():
        raise ValueError("uploads_indisponiveis")
    origem = origem.resolve()
    destino = args.destino.resolve()
    if destino == origem or destino in origem.parents or origem in destino.parents:
        raise ValueError("destino_deve_ser_separado")
    destino = _pasta_privada(args.destino)
    instante = datetime.now(UTC)
    nome = "backup-" + instante.strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
    with tempfile.TemporaryDirectory(prefix=".incompleto-", dir=destino) as temp:
        pasta = Path(temp)
        dump = pasta / ARQUIVOS[0]
        resultado = subprocess.run(
            ["pg_dump", "--no-password", "--format=custom", f"--file={dump}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=args.timeout_segundos, check=False,
        )
        if resultado.returncode:
            raise ValueError("pg_dump_falhou")
        _empacotar(origem, pasta / ARQUIVOS[1])
        manifesto = {
            "versao": 1, "criado_utc": instante.isoformat(),
            "arquivos": {nome: _metadados(pasta / nome) for nome in ARQUIVOS},
        }
        (pasta / "manifesto.json").write_text(json.dumps(manifesto, indent=2), encoding="utf-8")
        for item in pasta.iterdir():
            item.chmod(0o600)
        # Mesmo sistema de arquivos e nome imprevisível: publicar só quando completo.
        pasta.rename(destino / nome)
    return nome


def monitorar(args) -> str:
    if not math.isfinite(args.max_horas) or args.max_horas <= 0:
        raise ValueError("idade_maxima_invalida")
    if not args.destino.is_dir() or args.destino.is_symlink():
        raise ValueError("backup_inexistente")
    candidatos = sorted(
        (p for p in args.destino.iterdir() if p.name.startswith("backup-") and p.is_dir() and not p.is_symlink()),
        key=lambda p: p.name,
    )
    if not candidatos:
        raise ValueError("backup_inexistente")
    pasta = candidatos[-1]
    manifesto_path = pasta / "manifesto.json"
    if manifesto_path.is_symlink() or not manifesto_path.is_file():
        raise ValueError("manifesto_invalido")
    manifesto = json.loads(manifesto_path.read_text(encoding="utf-8"))
    criado = datetime.fromisoformat(manifesto["criado_utc"])
    if criado.tzinfo is None or criado > datetime.now(UTC) + timedelta(minutes=5):
        raise ValueError("data_invalida")
    if datetime.now(UTC) - criado > timedelta(hours=args.max_horas):
        raise ValueError("backup_desatualizado")
    if type(manifesto["versao"]) is not int or manifesto["versao"] != 1 or set(manifesto["arquivos"]) != set(ARQUIVOS):
        raise ValueError("manifesto_invalido")
    if any(_metadados(pasta / nome) != manifesto["arquivos"][nome] for nome in ARQUIVOS):
        raise ValueError("backup_divergente")
    return pasta.name


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    comandos = parser.add_subparsers(dest="comando", required=True)
    p = comandos.add_parser("criar")
    p.add_argument("--uploads", required=True, type=Path)
    p.add_argument("--destino", required=True, type=Path)
    p.add_argument("--confirmar-pausa-escritas", action="store_true")
    p.add_argument("--timeout-segundos", type=int, default=7200)
    p = comandos.add_parser("monitorar")
    p.add_argument("--destino", required=True, type=Path)
    p.add_argument("--max-horas", default=26, type=float)
    args = parser.parse_args()
    try:
        nome = criar(args) if args.comando == "criar" else monitorar(args)
    except Exception:
        # Não imprimir exceções do SO, pg_dump ou credenciais. O coletor deve
        # alertar com base no status e no código de saída.
        print(json.dumps({"evento": "backup", "operacao": args.comando, "resultado": "falha"}))
        return 1
    print(json.dumps({"evento": "backup", "operacao": args.comando, "resultado": "sucesso", "backup": nome}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
