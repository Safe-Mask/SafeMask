"""Inventário somente leitura: todo cenário usa banco e PDFs sintéticos."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import retencao_documentos
from app.models.log_auditoria import LogAuditoria
from app.models.usuario_equipe import UsuarioEquipe


def _sha(b):
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def cenario(seed, documento, tmp_path):
    db = seed["db"]
    raiz = tmp_path / "midia_privada"
    originais = raiz / "originais"
    censurados = raiz / "censurados"
    originais.mkdir(parents=True)
    censurados.mkdir()
    estranho = tmp_path / "NAO_LER_FORA.pdf"
    estranho.write_bytes(b"%PDF-CONTEUDO-FICTICIO-RESTRITO")
    dados = {}
    def criar(chave, *, legado=False, ativo=True, status="CONCLUIDO", tipo="normal", externo=False):
        original = f"%PDF-1.4\nORIGINAL_FICTICIO_{chave}".encode()
        tarja = f"%PDF-1.4\nTARJA_FICTICIA_{chave}".encode()
        digest = _sha(original)
        vinculo = (db.query(UsuarioEquipe).filter_by(user_id=seed["usuario_globex"].user_id).one()
                   .user_team_id if externo else seed["user_team_a"])
        doc = documento(vinculo, nome_original="NOME_FICTICIO_NAO_EXIBIR", ativo=ativo,
                        hash_documento=digest, hash_censurado=None if legado else _sha(tarja),
                        caminho_storage="", status_processamento=status)
        db.add(doc)
        db.flush()
        nome = f"{digest}_tarjado.pdf" if legado else f"{digest}_{doc.doc_id}_{'1'*32}_tarjado.pdf"
        if tipo == "manual":
            doc.hash_documento = _sha(tarja)
            doc.hash_censurado = _sha(tarja)
            nome = f"{doc.hash_documento}.pdf"
        doc.caminho_storage = f"/pasta-antiga-ficticia/{nome}"
        if tipo != "manual" and tipo != "missing_original":
            (originais / f"{digest}.pdf").write_bytes(b"%PDF-trocado" if tipo == "tamper_original" else original)
        if tipo == "symlink":
            (censurados / nome).symlink_to(estranho)
        elif tipo == "missing_censored":
            pass
        elif tipo == "tamper_censored":
            (censurados / nome).write_bytes(b"%PDF-trocado")
        elif tipo == "invalid_name":
            doc.caminho_storage = str(estranho)
        elif tipo == "invalid_reference":
            doc.hash_censurado = "REF-INVALIDA-FICTICIA"
            (censurados / nome).write_bytes(tarja)
        elif tipo == "pending":
            doc.hash_censurado = None
            doc.caminho_storage = ""
        else:
            (censurados / nome).write_bytes(tarja)
        dados[chave] = (doc, original, tarja)
        return doc
    criar("ok")
    criar("legacy", legado=True)
    criar("archive", legado=True, ativo=False)
    criar("origem_trocada", tipo="tamper_original")
    criar("ausente_origem", tipo="missing_original")
    criar("ausente_tarja", tipo="missing_censored")
    criar("tarja_trocada", tipo="tamper_censored")
    criar("link", tipo="symlink")
    criar("externo_caminho", tipo="invalid_name")
    criar("invalido", tipo="invalid_reference")
    criar("manual", tipo="manual")
    criar("pendente", status="AGUARDANDO", tipo="pending")
    criar("outra_org", externo=True, tipo="tamper_censored")
    db.commit()
    return {"raiz": raiz, "dados": dados, "fora": estranho,
            "operador": seed["usuario"].user_id, "operador_externo": seed["usuario_globex"].user_id,
            "banco": Path(db.get_bind().url.database), "db": db}


def _exec_cli(cenario, *, extras=(), volume=None, banco=None, confirmar=True, operador=None):
    env = {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH", "SYSTEMROOT", "TMPDIR") if k in os.environ}
    env.update({"ENVIRONMENT": "test", "SECRET_KEY": "somente-laboratorio-ficticio",
                "DATABASE_URL": f"sqlite:///{banco or cenario['banco']}",
                "SAFEMASK_PASTA_UPLOADS": str(volume or cenario["raiz"]),
                "PYTHONDONTWRITEBYTECODE": "1"})
    cmd = [sys.executable, "-m", "app.tarefas.inventariar_integridade", "--operador-id",
           str(operador if operador is not None else cenario["operador"])]
    if confirmar:
        cmd.append("--confirmar-pausa-escritas")
    return subprocess.run(cmd + list(extras), env=env, cwd=Path(__file__).resolve().parents[1],
                          capture_output=True, text=True, timeout=25)


def _snapshot(cenario):
    # Até metadados de escrita (tamanho/mtime) são comparados. Links nunca
    # são seguidos por esta fotografia da própria fixture.
    nomes = [cenario["banco"], cenario["fora"], *cenario["raiz"].rglob("*")]
    return {str(p): (p.lstat().st_mode, p.lstat().st_size, p.lstat().st_mtime_ns,
                     p.read_bytes() if p.is_file() and not p.is_symlink() else None)
            for p in nomes}


def test_cli_relatorio_agregado_isolado_e_somente_leitura(cenario):
    antes = _snapshot(cenario)
    resultado = _exec_cli(cenario)
    assert resultado.returncode == 1, resultado.stderr
    r = json.loads(resultado.stdout)
    assert r["modo"] == "somente_leitura" and r["resultado"] == "concluido"
    assert r["documentos"]["total"] == 12
    assert r["documentos"]["ativos"] == 11 and r["documentos"]["inativos"] == 1
    assert r["documentos"]["referencia_censurada_ausente"] == 3
    assert r["documentos"]["referencia_censurada_invalida"] == 1
    assert r["originais"]["verificado"] == 9
    assert r["originais"]["divergente"] == 1
    assert r["originais"]["ausente"] == 1
    assert r["originais"]["nao_previsto"] == 1
    assert r["censurados"]["verificado"] == 4
    assert r["censurados"]["legado_sem_referencia"] == 2
    assert r["censurados"]["ausente"] == 1
    assert r["censurados"]["divergente"] == 1
    assert r["censurados"]["irregular"] == 1
    assert r["censurados"]["referencia_invalida"] == 2
    assert r["censurados"]["nao_previsto"] == 1
    assert r["ativos_concluidos_pendentes"] == 8
    assert r["processamento_pendente"] == 1
    assert "FICTICIO" not in resultado.stdout + resultado.stderr
    assert str(cenario["raiz"]) not in resultado.stdout + resultado.stderr
    assert all(doc.hash_documento not in resultado.stdout + resultado.stderr
               for doc, _, _ in cenario["dados"].values())
    assert _snapshot(cenario) == antes
    assert not cenario["db"].query(LogAuditoria).count()
    assert cenario["dados"]["legacy"][0].hash_censurado is None


def test_sem_guardas_nunca_cria_banco_ou_volume(cenario, tmp_path):
    inexistente = tmp_path / "nao-criar.db"
    r = _exec_cli(cenario, banco=inexistente, confirmar=False)
    assert r.returncode == 2 and not inexistente.exists()
    r = _exec_cli(cenario, banco=inexistente)
    assert r.returncode == 2 and not inexistente.exists()
    volume = tmp_path / "nao-criar-volume"
    r = _exec_cli(cenario, volume=volume)
    assert r.returncode == 2 and not volume.exists()


def test_cli_recusa_volume_com_componente_symlink_e_nao_vaza_caminhos(cenario, tmp_path):
    link = tmp_path / "LINK_FICTICIO"
    link.symlink_to(cenario["raiz"], target_is_directory=True)
    r = _exec_cli(cenario, volume=link)
    assert r.returncode == 2
    assert "FICTICIO" not in r.stdout + r.stderr


def test_escopo_explicitamente_liderado_e_operador_invalido(cenario):
    r = _exec_cli(cenario, operador=cenario["operador_externo"])
    assert r.returncode == 1
    corpo = json.loads(r.stdout)
    assert corpo["documentos"]["total"] == 1 and corpo["censurados"]["divergente"] == 1
    r = _exec_cli(cenario, operador=999999)
    assert r.returncode == 2
    assert "999999" not in r.stdout + r.stderr


def test_lock_ocupado_encerra_inventario_sem_ler(cenario):
    from sqlalchemy.orm import Session

    from app.core.inventario_integridade import InventarioIndisponivel, inventariar
    with Session(cenario["db"].get_bind()) as db:
        with retencao_documentos.travar_armazenamento(db):
            with pytest.raises(InventarioIndisponivel):
                inventariar(db, cenario["operador"], cenario["raiz"])


def test_legado_e_link_nunca_abertos_e_referencias_invalidadas(cenario, monkeypatch):
    from sqlalchemy.orm import Session

    from app.core import inventario_integridade as inv

    nomes = []
    abrir = inv._abrir_sem_atime
    def vigiar(nome, flags, *, dir_fd):
        nomes.append(nome)
        return abrir(nome, flags, dir_fd=dir_fd)
    monkeypatch.setattr(inv, "_abrir_sem_atime", vigiar)
    with Session(cenario["db"].get_bind()) as db:
        r = inv.inventariar(db, cenario["operador"], cenario["raiz"])
    assert r["censurados"]["legado_sem_referencia"] == 2
    for chave in ("legacy", "archive", "link", "externo_caminho", "invalido", "outra_org"):
        doc, _, _ = cenario["dados"][chave]
        assert Path(doc.caminho_storage).name not in nomes
    assert cenario["fora"].name not in nomes


def test_alteracao_concorrente_na_leitura_nao_e_verificada(cenario, monkeypatch):
    from app.core import inventario_integridade as inv

    doc, _, _ = cenario["dados"]["ok"]
    nome = Path(doc.caminho_storage).name
    arquivo = cenario["raiz"] / "censurados" / nome
    ler = os.read
    alterou = False
    def mutar(fd, tamanho):
        nonlocal alterou
        bloco = ler(fd, tamanho)
        if not alterou:
            alterou = True
            arquivo.write_bytes(b"%PDF-ALTERACAO-CONCORRENTE-FICTICIA")
        return bloco
    monkeypatch.setattr(inv.os, "read", mutar)
    with inv._diretorios(cenario["raiz"]) as (_, censurados):
        assert inv._inspecionar(censurados, nome, doc.hash_censurado) == "instavel"


def test_candidatos_originais_ambiguos_e_digest_invalido_nao_sao_lidos(cenario):
    from sqlalchemy.orm import Session

    from app.core import inventario_integridade as inv

    doc, original, _ = cenario["dados"]["ok"]
    (cenario["raiz"] / "originais" / f"{doc.hash_documento}.PDF").write_bytes(original)
    doc_ruim = cenario["dados"]["tarja_trocada"][0]
    doc_ruim.hash_documento = "../NAO-LER-FICTICIO"
    cenario["db"].commit()
    with Session(cenario["db"].get_bind()) as db:
        r = inv.inventariar(db, cenario["operador"], cenario["raiz"])
    assert r["originais"]["ambiguo"] == 1
    assert r["originais"]["referencia_invalida"] == 1


def test_copia_sqlite_com_sidecar_recusada_e_sem_opcao_escrita(cenario):
    # Não criar WAL ao lado de um banco aberto: utilizar cópia isolada,
    # com sidecar fictício para testar a rejeição antes de conexão.
    copia = cenario["banco"].with_name("copia.db")
    copia.write_bytes(cenario["banco"].read_bytes())
    sidecar = Path(str(copia) + "-wal")
    sidecar.write_bytes(b"ARQUIVO-FICTICIO")
    antes = copia.read_bytes(), sidecar.read_bytes()
    r = _exec_cli(cenario, banco=copia)
    assert r.returncode == 2
    assert (copia.read_bytes(), sidecar.read_bytes()) == antes
    r = _exec_cli(cenario, extras=("--executar", "SEGREDO-FICTICIO"))
    assert r.returncode == 2
    assert "SEGREDO" not in r.stderr + r.stdout


def test_transacao_sqlite_bloqueia_dml_mesmo_com_engine_de_escrita(cenario):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    from sqlalchemy.orm import Session

    from app.core.inventario_integridade import _snapshot_db

    with Session(cenario["db"].get_bind()) as db:
        antes = cenario["banco"].read_bytes()
        with _snapshot_db(db):
            with pytest.raises(DBAPIError):
                db.execute(text("DELETE FROM documentos"))
        assert cenario["banco"].read_bytes() == antes
        # A pragma não fica alterada no pool do chamador.
        assert db.execute(text("PRAGMA query_only")).scalar_one() == 0


def test_volume_trocado_durante_inventario_recusa_relatorio(cenario, monkeypatch):
    from sqlalchemy.orm import Session

    from app.core import inventario_integridade as inv

    real = inv._inspecionar
    trocou = False
    def trocar(*args):
        nonlocal trocou
        resultado = real(*args)
        if not trocou:
            trocou = True
            orig = cenario["raiz"] / "originais"
            orig.rename(orig.with_name("originais-troca-ficticia"))
            orig.mkdir()
        return resultado
    monkeypatch.setattr(inv, "_inspecionar", trocar)
    with Session(cenario["db"].get_bind()) as db:
        with pytest.raises(inv.InventarioIndisponivel):
            inv.inventariar(db, cenario["operador"], cenario["raiz"])


def test_relatorio_sem_pendencias_sai_zero(cenario):
    # Selecionar o tenant de outra organização que só tem um documento,
    # corrigindo exclusivamente a fixture sintética antes do inventário.
    doc, _, tarja = cenario["dados"]["outra_org"]
    caminho = cenario["raiz"] / "censurados" / Path(doc.caminho_storage).name
    caminho.write_bytes(tarja)
    r = _exec_cli(cenario, operador=cenario["operador_externo"])
    assert r.returncode == 0
    relatorio = json.loads(r.stdout)
    assert relatorio["documentos"]["total"] == 1
    assert relatorio["documentos_com_pendencia"] == 0


def test_vinculo_inconsistente_de_autor_externo_nao_entra_no_inventario(cenario, seed, documento, monkeypatch):
    from sqlalchemy.orm import Session

    from app.core import inventario_integridade as inv

    db = cenario["db"]
    vinculo = UsuarioEquipe(user_id=seed["usuario_globex"].user_id,
                           team_id=seed["equipe_a"].team_id,
                           cargo_id=seed["cargo_lider"].cargo_id)
    db.add(vinculo)
    db.flush()
    origem = b"%PDF-FICTICIO-VINCULO-TENANT-CRUZADO"
    digest = _sha(origem)
    doc = documento(vinculo.user_team_id, hash_documento=digest, hash_censurado=digest,
                    caminho_storage=f"{digest}.pdf")
    db.add(doc)
    db.flush()
    (cenario["raiz"] / "censurados" / doc.caminho_storage).write_bytes(origem)
    nome_fora = doc.caminho_storage
    db.commit()
    nomes = []
    abrir = inv._abrir_sem_atime
    def vigiar(nome, flags, *, dir_fd):
        nomes.append(nome)
        return abrir(nome, flags, dir_fd=dir_fd)
    monkeypatch.setattr(inv, "_abrir_sem_atime", vigiar)
    with Session(db.get_bind()) as leitura:
        r = inv.inventariar(leitura, cenario["operador"], cenario["raiz"])
    assert r["documentos"]["total"] == 12
    assert nome_fora not in nomes


def test_inventario_hash_legado_autorreferenciado_corresponde_a_referencia_preexistente(cenario):
    from app.core import inventario_integridade as inv

    doc, _, _ = cenario["dados"]["manual"]
    doc.hash_censurado = None
    cenario["db"].commit()
    nome = inv._nome_censurado(doc)
    with inv._diretorios(cenario["raiz"]) as (_, censurados):
        assert inv._censurado(doc, censurados, nome) == "verificado"
    (cenario["raiz"] / "censurados" / nome).write_bytes(b"%PDF-trocado")
    with inv._diretorios(cenario["raiz"]) as (_, censurados):
        assert inv._censurado(doc, censurados, nome) == "divergente"
    assert doc.hash_censurado is None
