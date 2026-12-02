"""Expurgo testado exclusivamente em banco e PDFs fictícios."""
import json
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.core import fila, retencao_documentos
from app.models.documentos import Documento
from app.models.log_auditoria import LogAuditoria
from app.models.usuario_equipe import UsuarioEquipe
from tests.test_retencao_documentos import VAR, _arquivos, _deletar, _expirar, _upload

VAR_EXECUTAR = "SAFEMASK_EXPURGO_DOCUMENTOS"


@pytest.fixture
def habilitado(monkeypatch):
    monkeypatch.setenv(VAR, "30")
    monkeypatch.setenv(VAR_EXECUTAR, "true")


def _expurgo(seed, tmp_path, *, executar=False, **kwargs):
    from app.core.expurgo_documentos import expurgar_vencidos
    return expurgar_vencidos(seed["db"], seed["usuario"], originais=tmp_path / "originais",
        censurados=tmp_path / "censurados", executar=executar, **kwargs)


def _arquivado(client, seed, scanner_registrado):
    doc = _upload(client, seed, scanner_registrado)
    assert _deletar(client, seed, doc).status_code == 200
    _expirar(seed, doc)
    return doc


def test_simulacao_nao_altera_banco_arquivos_nem_auditoria(client, seed, scanner_registrado, habilitado, tmp_path):
    doc = _arquivado(client, seed, scanner_registrado)
    antes = _arquivos(tmp_path)
    logs = seed["db"].query(LogAuditoria).count()
    r = _expurgo(seed, tmp_path)
    assert r["modo"] == "simulacao" and r["elegiveis"] == 1
    assert r["documentos_excluidos"] == 0 and r["arquivos_apagados"] == 0
    assert seed["db"].get(Documento, doc.doc_id) is not None
    assert _arquivos(tmp_path) == antes
    assert seed["db"].query(LogAuditoria).count() == logs


def test_aplicacao_exige_habilitacao_explicita(client, seed, scanner_registrado, habilitado, monkeypatch, tmp_path):
    doc = _arquivado(client, seed, scanner_registrado)
    monkeypatch.delenv(VAR_EXECUTAR)
    with pytest.raises(retencao_documentos.ConfiguracaoInvalida):
        _expurgo(seed, tmp_path, executar=True)
    assert seed["db"].get(Documento, doc.doc_id) is not None
    assert _arquivos(tmp_path)


def test_retencao_desativada_nao_expurga(client, seed, scanner_registrado, habilitado, monkeypatch, tmp_path):
    doc = _arquivado(client, seed, scanner_registrado)
    monkeypatch.delenv(VAR)
    with pytest.raises(retencao_documentos.ConfiguracaoInvalida):
        _expurgo(seed, tmp_path, executar=True)
    assert seed["db"].get(Documento, doc.doc_id) is not None


def test_vencimento_inclusivo_e_protecao_de_status(client, seed, scanner_registrado, habilitado, tmp_path):
    doc = _arquivado(client, seed, scanner_registrado)
    instante = datetime.now(UTC)
    doc.expurgo_em = instante.replace(tzinfo=None) + timedelta(microseconds=1)
    seed["db"].commit()
    assert _expurgo(seed, tmp_path, agora=instante)["elegiveis"] == 0
    doc.expurgo_em = instante.replace(tzinfo=None)
    doc.status_processamento = "PROCESSANDO"
    seed["db"].commit()
    assert _expurgo(seed, tmp_path, agora=instante)["elegiveis"] == 0
    doc.status_processamento = "CONCLUIDO"
    seed["db"].commit()
    assert _expurgo(seed, tmp_path, agora=instante)["elegiveis"] == 1


def test_expurgo_preserva_compartilhamento_e_remove_ultima_referencia(client, seed, scanner_registrado, habilitado, tmp_path):
    doc = _upload(client, seed, scanner_registrado, compartilhar=True)
    copia = seed["db"].query(Documento).filter(Documento.doc_id != doc.doc_id).one()
    doc_id, copia_id = doc.doc_id, copia.doc_id
    assert _deletar(client, seed, doc).status_code == 200
    _expirar(seed, doc)
    antes = _arquivos(tmp_path)
    r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 1 and r["arquivos_apagados"] == 0
    assert seed["db"].get(Documento, doc_id) is None
    assert seed["db"].get(Documento, copia_id) is not None and _arquivos(tmp_path) == antes
    vinculo = seed["db"].get(UsuarioEquipe, seed["user_team_b"])
    vinculo.cargo_id = seed["cargo_lider"].cargo_id
    seed["db"].commit()
    copia = seed["db"].get(Documento, copia_id)
    assert _deletar(client, seed, copia).status_code == 200
    _expirar(seed, copia)
    r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 1 and r["arquivos_apagados"] == len(antes)
    assert _arquivos(tmp_path) == []
    assert seed["db"].query(LogAuditoria).filter_by(acao="expurgar_documento", resultado="sucesso").count() == 2


def test_expurgo_fora_do_tenant_ou_sem_cargo_nao_exclui(client, seed, scanner_registrado, habilitado, tmp_path):
    from app.core.expurgo_documentos import expurgar_vencidos
    doc = _arquivado(client, seed, scanner_registrado)
    kwargs = dict(originais=tmp_path / "originais", censurados=tmp_path / "censurados", executar=True)
    assert expurgar_vencidos(seed["db"], seed["usuario_globex"], **kwargs)["documentos_excluidos"] == 0
    vinculo = seed["db"].get(UsuarioEquipe, seed["user_team_a"])
    vinculo.cargo_id = seed["cargo_membro"].cargo_id
    seed["db"].commit()
    assert _expurgo(seed, tmp_path, executar=True)["documentos_excluidos"] == 0
    assert seed["db"].get(Documento, doc.doc_id) is not None and _arquivos(tmp_path)


def test_expurgo_respeita_lock_documento_e_storage(client, seed, scanner_registrado, habilitado, tmp_path):
    doc = _arquivado(client, seed, scanner_registrado)
    with fila.travar_documento(seed["db"], doc.doc_id) as adquirido:
        assert adquirido
        assert _expurgo(seed, tmp_path, executar=True)["ocupados"] == 1
    with retencao_documentos.travar_armazenamento(seed["db"]) as adquirido:
        assert adquirido
        assert _expurgo(seed, tmp_path, executar=True)["ocupados"] == 1
    assert seed["db"].get(Documento, doc.doc_id) is not None


def test_falha_no_disco_preserva_registro_para_retry(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch):
    doc = _arquivado(client, seed, scanner_registrado)
    doc_id = doc.doc_id
    destino = Path(doc.caminho_storage)
    unlink = Path.unlink

    def falhar(p, *args, **kwargs):
        if p == destino:
            raise PermissionError("erro fictício")
        return unlink(p, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", falhar)
        r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 0 and r["falhas_arquivos"] == 1
    assert seed["db"].get(Documento, doc_id) is not None
    assert seed["db"].query(LogAuditoria).filter_by(acao="expurgar_documento", resultado="erro").count() == 1
    assert seed["db"].query(LogAuditoria).filter_by(acao="expurgar_documento", resultado="sucesso").count() == 0
    r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 1 and _arquivos(tmp_path) == []
    assert seed["db"].get(Documento, doc_id) is None


def test_falha_auditoria_inicio_nao_remove_bytes(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch):
    doc = _arquivado(client, seed, scanner_registrado)
    antes = _arquivos(tmp_path)
    monkeypatch.setattr(retencao_documentos, "registrar", lambda *args, **kwargs: None)
    r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 0 and r["falhas"] == 1
    assert seed["db"].get(Documento, doc.doc_id) is not None and _arquivos(tmp_path) == antes


def test_falha_auditoria_final_permite_retry_sem_recuperar_expirado(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch):
    doc = _arquivado(client, seed, scanner_registrado)
    doc_id = doc.doc_id
    registrar = retencao_documentos.registrar

    def falhar_final(*args, **kwargs):
        if len(args) > 3 and args[3] == "expurgar_documento":
            return None
        return registrar(*args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(retencao_documentos, "registrar", falhar_final)
        r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 0 and r["falhas"] == 1
    assert seed["db"].get(Documento, doc_id) is not None
    assert not seed["db"].get(Documento, doc_id).ativo
    assert _arquivos(tmp_path) == []
    assert _expurgo(seed, tmp_path, executar=True)["documentos_excluidos"] == 1


def test_expurgo_nao_segue_symlink_nem_prefixo_alheio(client, seed, scanner_registrado, habilitado, tmp_path):
    doc = _arquivado(client, seed, scanner_registrado)
    destino = Path(doc.caminho_storage)
    externo = tmp_path / "fora.pdf"
    externo.write_bytes(b"arquivo ficticio fora do storage")
    destino.unlink()
    destino.symlink_to(externo)
    vizinho = destino.with_name(f"{doc.hash_documento}_nao_e_formato_conhecido.pdf")
    vizinho.write_bytes(b"nao remover")
    r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 0 and r["falhas_arquivos"] == 1
    assert externo.is_file() and vizinho.is_file() and destino.is_symlink()


def test_cli_simula_por_padrao_e_job_exemplo_inativo(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch, capsys):
    from app.tarefas import expurgar_documentos
    doc = _arquivado(client, seed, scanner_registrado)
    monkeypatch.setattr(expurgar_documentos, "SessionLocal", lambda: nullcontext(seed["db"]))
    monkeypatch.setattr(expurgar_documentos.armazenamento, "pasta_uploads", lambda: tmp_path)
    assert expurgar_documentos.main(["--operador-id", str(seed["usuario"].user_id)]) == 0
    assert json.loads(capsys.readouterr().out)["modo"] == "simulacao"
    assert seed["db"].get(Documento, doc.doc_id) is not None
    exemplo = Path(__file__).resolve().parents[2] / "scripts" / "expurgo" / "crontab.example"
    linhas = [linha for linha in exemplo.read_text().splitlines() if linha.strip()]
    assert all(linha.lstrip().startswith("#") for linha in linhas)
    assert any("app.tarefas.expurgar_documentos" in linha and "--executar" in linha for linha in linhas)


def test_primeira_tentativa_sem_artefatos_preserva_registro(client, seed, scanner_registrado, habilitado, tmp_path):
    doc = _arquivado(client, seed, scanner_registrado)
    # Simular volume errado/vazio. Não há log durável de expurgo anterior.
    for pasta in ("originais", "censurados"):
        for p in (tmp_path / pasta).glob("*.pdf"):
            p.unlink()
    r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 0 and r["invalidos"] == 1
    assert seed["db"].get(Documento, doc.doc_id) is not None
    assert seed["db"].query(LogAuditoria).filter_by(acao="iniciar_expurgo_documento").count() == 0


def test_referencia_relativa_externa_preservada_para_revisao(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch):
    doc = _arquivado(client, seed, scanner_registrado)
    pasta = tmp_path / "fora"
    pasta.mkdir()
    caminho = pasta / Path(doc.caminho_storage).name
    caminho.write_bytes(b"arquivo externo ficticio")
    monkeypatch.chdir(tmp_path)
    doc.caminho_storage = f"fora/{caminho.name}"
    seed["db"].commit()
    r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 0 and r["invalidos"] == 1
    assert caminho.is_file() and seed["db"].get(Documento, doc.doc_id) is not None


def test_referencia_invalida_aparece_em_simulacao_sem_auditoria(client, seed, scanner_registrado, habilitado, tmp_path):
    doc = _arquivado(client, seed, scanner_registrado)
    doc.hash_documento = "*"
    seed["db"].commit()
    logs = seed["db"].query(LogAuditoria).count()
    assert _expurgo(seed, tmp_path)["invalidos"] == 1
    assert seed["db"].query(LogAuditoria).count() == logs


def test_compartilhamento_cruza_tenants_sem_apagar_bytes(client, seed, scanner_registrado, habilitado, tmp_path, documento):
    doc = _arquivado(client, seed, scanner_registrado)
    vinculo = seed["db"].query(UsuarioEquipe).filter_by(user_id=seed["usuario_globex"].user_id).one()
    copia = documento(vinculo.user_team_id, hash_documento=doc.hash_documento, caminho_storage=doc.caminho_storage)
    seed["db"].add(copia)
    seed["db"].commit()
    antes = _arquivos(tmp_path)
    r = _expurgo(seed, tmp_path, executar=True)
    assert r["documentos_excluidos"] == 1 and r["compartilhados"] == 1
    assert r["arquivos_apagados"] == 0 and _arquivos(tmp_path) == antes
    assert seed["db"].get(Documento, copia.doc_id) is not None


def test_cli_executa_com_duplo_opt_in_somente_ficticio(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch, capsys):
    from app.tarefas import expurgar_documentos
    doc = _arquivado(client, seed, scanner_registrado)
    doc_id = doc.doc_id
    monkeypatch.setattr(expurgar_documentos, "SessionLocal", lambda: nullcontext(seed["db"]))
    monkeypatch.setattr(expurgar_documentos.armazenamento, "pasta_uploads", lambda: tmp_path)
    monkeypatch.setenv("SAFEMASK_PASTA_UPLOADS", str(tmp_path))
    assert expurgar_documentos.main(["--operador-id", str(seed["usuario"].user_id), "--limite", "1", "--executar"]) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["documentos_excluidos"] == 1 and r["modo"] == "execucao"
    assert seed["db"].get(Documento, doc_id) is None and _arquivos(tmp_path) == []


def _configurar_cli_agendado(monkeypatch, seed, tmp_path):
    from app.tarefas import expurgar_documentos
    monkeypatch.setattr(expurgar_documentos, "SessionLocal", lambda: nullcontext(seed["db"]))
    monkeypatch.setattr(expurgar_documentos.armazenamento, "pasta_uploads", lambda: tmp_path)
    monkeypatch.setenv("SAFEMASK_EXPURGO_AGENDADO", "true")
    monkeypatch.setenv("SAFEMASK_EXPURGO_OPERADOR_ID", str(seed["usuario"].user_id))
    monkeypatch.setenv("SAFEMASK_PASTA_UPLOADS", str(tmp_path))
    return expurgar_documentos


def test_agendado_recusa_sem_habilitacao(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch):
    doc = _arquivado(client, seed, scanner_registrado)
    cli = _configurar_cli_agendado(monkeypatch, seed, tmp_path)
    monkeypatch.delenv("SAFEMASK_EXPURGO_AGENDADO")
    assert cli.main(["--agendado"]) == 2
    assert seed["db"].get(Documento, doc.doc_id) is not None and _arquivos(tmp_path)


def test_agendado_simula_mesmo_com_aplicacao_habilitada(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch, capsys):
    doc = _arquivado(client, seed, scanner_registrado)
    cli = _configurar_cli_agendado(monkeypatch, seed, tmp_path)
    assert cli.main(["--agendado"]) == 0
    assert json.loads(capsys.readouterr().out)["modo"] == "simulacao"
    assert seed["db"].get(Documento, doc.doc_id) is not None and _arquivos(tmp_path)


@pytest.mark.parametrize("variavel,valor", [("SAFEMASK_EXPURGO_OPERADOR_ID", "abc"),
    ("SAFEMASK_EXPURGO_OPERADOR_ID", "0"), ("SAFEMASK_PASTA_UPLOADS", "relativo")])
def test_agendado_exige_operador_e_volume_explicitos(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch, variavel, valor):
    doc = _arquivado(client, seed, scanner_registrado)
    cli = _configurar_cli_agendado(monkeypatch, seed, tmp_path)
    monkeypatch.setenv(variavel, valor)
    assert cli.main(["--agendado", "--executar"]) == 2
    assert seed["db"].get(Documento, doc.doc_id) is not None and _arquivos(tmp_path)


def test_agendado_operador_parametro_divergente_recusado(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch):
    doc = _arquivado(client, seed, scanner_registrado)
    cli = _configurar_cli_agendado(monkeypatch, seed, tmp_path)
    assert cli.main(["--agendado", "--operador-id", str(seed["usuario_globex"].user_id), "--executar"]) == 2
    assert seed["db"].get(Documento, doc.doc_id) is not None and _arquivos(tmp_path)


def test_agendado_execucao_requer_flag_e_guarda_especifica(client, seed, scanner_registrado, habilitado, tmp_path, monkeypatch, capsys):
    doc = _arquivado(client, seed, scanner_registrado)
    doc_id = doc.doc_id
    cli = _configurar_cli_agendado(monkeypatch, seed, tmp_path)
    monkeypatch.delenv(VAR_EXECUTAR)
    assert cli.main(["--agendado", "--executar"]) == 2
    assert seed["db"].get(Documento, doc_id) is not None
    monkeypatch.setenv(VAR_EXECUTAR, "true")
    assert cli.main(["--agendado", "--executar"]) == 0
    assert json.loads(capsys.readouterr().out)["documentos_excluidos"] == 1
    assert seed["db"].get(Documento, doc_id) is None and not _arquivos(tmp_path)


def test_templates_systemd_nao_executam_por_padrao():
    pasta = Path(__file__).resolve().parents[2] / "scripts" / "expurgo"
    servico = (pasta / "safemask-expurgo-documentos.service.example").read_text()
    timer = (pasta / "safemask-expurgo-documentos.timer.example").read_text()
    ambiente = (pasta / "expurgo-documentos.env.example").read_text()
    comando = next(linha for linha in servico.splitlines() if linha.startswith("ExecStart="))
    assert "app.tarefas.expurgar_documentos --agendado" in comando and "--executar" not in comando
    assert "Unit=safemask-expurgo-documentos.service" in timer and "Persistent=false" in timer
    assert "OnCalendar=" in timer
    assert all(linha.lstrip().startswith("#") for linha in ambiente.splitlines() if linha.strip())
