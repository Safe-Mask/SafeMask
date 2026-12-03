"""A aprovação é uma condição adicional, nunca uma exceção à matriz."""
import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from app.core import fila
from app.core.security import criar_token_jwt
from app.models.log_auditoria import LogAuditoria
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe
from tests.conftest import CONTEUDO_CENSURADO, CONTEUDO_PDF

FLAG = "SAFEMASK_EXIGIR_APROVACAO_DESMASCARAMENTO"
TABELA = "solicitacao_desmascaramento"


def auth(usuario):
    return {"Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email})}"}


@pytest.fixture
def caso(seed, documento, tmp_path, monkeypatch):
    monkeypatch.delenv(FLAG, raising=False)
    monkeypatch.delenv("SAFEMASK_NIVEL_MIN_DESCENSURA", raising=False)
    db = seed["db"]

    def pessoa(nome, cargo, equipe):
        u = Usuario(nome=nome, email=f"{nome}@empresa.example.com", senha_hash="hash-ficticio",
                    organizacao_id=seed["organizacao"].organizacao_id)
        db.add(u)
        db.flush()
        v = UsuarioEquipe(user_id=u.user_id, team_id=equipe.team_id, cargo_id=cargo.cargo_id)
        db.add(v)
        db.flush()
        return u, v

    lider, vinculo = pessoa("lider2", seed["cargo_lider"], seed["equipe_a"])
    supervisor, vinc_sup = pessoa("supervisor", seed["cargo_supervisor"], seed["equipe_a"])
    outro, _ = pessoa("outro", seed["cargo_lider"], seed["equipe_b"])
    digest = hashlib.sha256(CONTEUDO_PDF).hexdigest()
    nome = f"{digest}_tarjado.pdf"
    (tmp_path / "originais").mkdir(exist_ok=True)
    (tmp_path / "censurados").mkdir(exist_ok=True)
    (tmp_path / "originais" / f"{digest}.pdf").write_bytes(CONTEUDO_PDF)
    (tmp_path / "censurados" / nome).write_bytes(CONTEUDO_CENSURADO)
    doc = documento(seed["user_team_a"], hash_documento=digest, caminho_storage=nome,
                    tamanho_bytes=len(CONTEUDO_PDF))
    db.add(doc)
    db.commit()
    return {"db": db, "doc": doc, "dono": seed["usuario"], "aprovador": lider, "vinculo": vinculo,
            "supervisor": supervisor, "vinc_sup": vinc_sup, "externo": seed["usuario_globex"],
            "outro": outro, "cargo_membro": seed["cargo_membro"]}


def rota(caso):
    return f"/documentos/{caso['doc'].doc_id}/solicitacoes-desmascaramento"


def solicitar(client, caso, quem="dono", versao="original"):
    return client.post(rota(caso), headers=auth(caso[quem]),
                       json={"versao": versao, "motivo": "verificacao"})


def decidir(client, caso, sid, quem="aprovador", acao="aprovar"):
    return client.post(f"{rota(caso)}/{sid}/decisao", headers=auth(caso[quem]), json={"acao": acao})


def acesso(client, caso, quem="dono", versao="original"):
    return client.get(f"/documentos/{caso['doc'].doc_id}/{versao}", headers=auth(caso[quem]))


def test_gate_off_preserva_matriz_e_gate_on_exige_aprovacao(client, caso, monkeypatch):
    assert acesso(client, caso).status_code == 200
    assert acesso(client, caso, "supervisor").status_code == 403
    monkeypatch.setenv(FLAG, "true")
    assert acesso(client, caso).status_code == 403
    assert acesso(client, caso, versao="parcial").status_code == 403  # integral por cargo
    assert client.get(f"/documentos/censurados/{caso['doc'].doc_id}/arquivo",
                      headers=auth(caso["dono"])).status_code == 200


def test_fluxo_original_e_parcial_integral_exigem_mesma_aprovacao(client, caso, monkeypatch):
    monkeypatch.setenv(FLAG, "true")
    r = solicitar(client, caso)
    assert r.status_code == 201, r.text
    sid = r.json()["solicitacao_id"]
    assert solicitar(client, caso).status_code == 409
    assert decidir(client, caso, sid, "dono").status_code == 403
    assert decidir(client, caso, sid, "supervisor").status_code == 403
    assert decidir(client, caso, sid).status_code == 200
    assert decidir(client, caso, sid).status_code == 409
    assert acesso(client, caso).content == CONTEUDO_PDF
    assert acesso(client, caso, versao="parcial").content == CONTEUDO_PDF
    assert decidir(client, caso, sid, "dono", "revogar").status_code == 200
    assert acesso(client, caso).status_code == 403


def test_nao_eleva_rbac_nem_confunde_parcial_com_integral(client, caso, monkeypatch):
    monkeypatch.setenv(FLAG, "true")
    assert solicitar(client, caso, "supervisor", "original").status_code == 403
    # A rota /parcial do líder entrega o original, e só pode ser aprovada como tal.
    assert solicitar(client, caso, "dono", "parcial").status_code == 403
    r = solicitar(client, caso, "supervisor", "parcial")
    assert r.status_code == 201
    assert decidir(client, caso, r.json()["solicitacao_id"]).status_code == 200
    assert acesso(client, caso, "supervisor", "parcial").status_code == 200
    assert acesso(client, caso, "supervisor", "original").status_code == 403
    monkeypatch.setenv("SAFEMASK_NIVEL_MIN_DESCENSURA", "2")
    # Mudança de política faria /parcial entregar original: a aprovação anterior
    # não pode autorizar o novo acesso.
    assert acesso(client, caso, "supervisor", "parcial").status_code == 403


def test_isolamento_e_listagem(client, caso):
    r = solicitar(client, caso)
    sid = r.json()["solicitacao_id"]
    for quem in ("externo", "outro"):
        assert solicitar(client, caso, quem).status_code == 404
        assert decidir(client, caso, sid, quem).status_code == 404
        assert client.get(rota(caso), headers=auth(caso[quem])).status_code == 404
    assert client.get(rota(caso), headers=auth(caso["supervisor"])).json()["solicitacoes"] == []
    itens = client.get(rota(caso), headers=auth(caso["aprovador"])).json()["solicitacoes"]
    assert [i["solicitacao_id"] for i in itens] == [sid]
    assert "assinatura_documento" not in itens[0] and "caminho_storage" not in itens[0]


def test_expiracao_e_recusa(client, caso, monkeypatch):
    monkeypatch.setenv(FLAG, "true")
    sid = solicitar(client, caso).json()["solicitacao_id"]
    assert decidir(client, caso, sid, acao="recusar").status_code == 200
    assert acesso(client, caso).status_code == 403
    sid = solicitar(client, caso).json()["solicitacao_id"]
    assert decidir(client, caso, sid).status_code == 200
    caso["db"].execute(text(f"UPDATE {TABELA} SET expira_em=:data WHERE solicitacao_id=:id"),
                       {"data": datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1), "id": sid})
    caso["db"].commit()
    assert acesso(client, caso).status_code == 403
    assert solicitar(client, caso).status_code == 201


@pytest.mark.parametrize("mudanca", ["cargo_aprovador", "nivel_documento", "cargo_solicitante"])
def test_revalida_decisao_no_acesso(client, caso, monkeypatch, mudanca):
    monkeypatch.setenv(FLAG, "true")
    sid = solicitar(client, caso).json()["solicitacao_id"]
    assert decidir(client, caso, sid).status_code == 200
    if mudanca == "cargo_aprovador":
        caso["vinculo"].cargo_id = caso["cargo_membro"].cargo_id
    elif mudanca == "nivel_documento":
        caso["doc"].nivel_seguranca = 2
    else:
        from app.models.usuario_equipe import UsuarioEquipe
        vinc = caso["db"].query(UsuarioEquipe).filter_by(
            user_id=caso["dono"].user_id, team_id=caso["vinculo"].team_id).one()
        vinc.cargo_id = caso["cargo_membro"].cargo_id
    caso["db"].commit()
    assert acesso(client, caso).status_code == 403


def test_trava_concorrente_e_auditoria_atomica(client, caso, monkeypatch):
    r = solicitar(client, caso)
    sid = r.json()["solicitacao_id"]
    with fila.travar_documento(caso["db"], caso["doc"].doc_id) as adquiriu:
        assert adquiriu
        assert decidir(client, caso, sid).status_code == 409
    from app.core import aprovacao_desmascaramento
    monkeypatch.setattr(aprovacao_desmascaramento, "registrar", lambda *a, **kw: None)
    assert decidir(client, caso, sid).status_code == 503
    estado = caso["db"].execute(text(f"SELECT estado FROM {TABELA} WHERE solicitacao_id=:id"), {"id": sid}).scalar()
    assert estado == "pendente"


def test_motivo_controlado_sem_dado_sensivel_e_auditoria(client, caso):
    r = client.post(rota(caso), headers=auth(caso["dono"]),
                    json={"versao": "original", "motivo": "TEXTO-FICTICIO-NAO-LOGAR"})
    assert r.status_code == 422
    r = solicitar(client, caso)
    assert r.status_code == 201
    assert decidir(client, caso, r.json()["solicitacao_id"]).status_code == 200
    eventos = caso["db"].query(LogAuditoria).filter(LogAuditoria.acao.in_(
        ["solicitar_desmascaramento", "aprovar_desmascaramento"])).all()
    assert len(eventos) == 2
    assert all(e.detalhe == f"original:{r.json()['solicitacao_id']}" for e in eventos)
    assert all(e.alvo_user_id is None for e in eventos)


def test_config_invalida_nao_desliga_gate(client, caso, monkeypatch):
    monkeypatch.setenv(FLAG, "typo")
    assert acesso(client, caso).status_code == 503


def test_escopo_antes_da_trava(client, caso):
    with fila.travar_documento(caso["db"], caso["doc"].doc_id) as livre:
        assert livre
        assert solicitar(client, caso, "externo").status_code == 404
        assert decidir(client, caso, 1, "externo").status_code == 404


def test_rebaixar_e_promover_nao_reativa_aprovacao(client, caso, monkeypatch):
    monkeypatch.setenv(FLAG, "true")
    sid = solicitar(client, caso).json()["solicitacao_id"]
    assert decidir(client, caso, sid).status_code == 200
    url = f"/equipes/{caso['vinculo'].team_id}/membros/{caso['aprovador'].user_id}"
    for cargo in ("membro", "lider"):
        assert client.patch(url, headers=auth(caso["dono"]), json={"cargo": cargo}).status_code == 200
    assert acesso(client, caso).status_code == 403


def test_lixeira_e_restauracao_nao_reativam_aprovacao(client, caso, monkeypatch):
    monkeypatch.setenv(FLAG, "true")
    monkeypatch.setenv("SAFEMASK_RETENCAO_DOCUMENTOS_DIAS", "7")
    sid = solicitar(client, caso).json()["solicitacao_id"]
    assert decidir(client, caso, sid).status_code == 200
    url = f"/documentos/{caso['doc'].doc_id}"
    assert client.delete(url + "?modo_esperado=lixeira", headers=auth(caso["dono"])).status_code == 200
    assert client.post(url + "/restaurar", headers=auth(caso["dono"])).status_code == 200
    assert acesso(client, caso).status_code == 403


def test_aprovacao_nao_dispensa_integridade(client, caso, monkeypatch):
    from app.routes import documentos

    monkeypatch.setenv(FLAG, "true")
    monkeypatch.setenv("SAFEMASK_INTEGRIDADE_ESTRITA", "true")
    caso["doc"].hash_censurado = hashlib.sha256(CONTEUDO_CENSURADO).hexdigest()
    caso["db"].commit()
    sid = solicitar(client, caso).json()["solicitacao_id"]
    assert decidir(client, caso, sid).status_code == 200
    resposta = acesso(client, caso)
    assert resposta.status_code == 200
    assert resposta.headers["X-SafeMask-Integridade"] == "verificado"
    caminho = documentos.ORIGINAIS_DIR / f"{caso['doc'].hash_documento}.pdf"
    caminho.write_bytes(b"%PDF-1.4\nALTERADO")
    for versao in ("original", "parcial"):
        resposta = acesso(client, caso, versao=versao)
        assert resposta.status_code == 409
        assert "ALTERADO" not in resposta.text
    log = caso["db"].query(LogAuditoria).filter_by(doc_id=caso["doc"].doc_id).order_by(
        LogAuditoria.log_id.desc()).first()
    assert log.resultado == "negado" and log.detalhe == "integridade_hash_divergente"


def test_contrato_interface_revalida_versao_e_acoes(client, caso, monkeypatch):
    def estado(quem):
        return client.get(rota(caso), headers=auth(caso[quem])).json()

    sem_gate = estado("dono")
    assert sem_gate["aprovacao_exigida"] is False
    assert sem_gate["versao_permitida"] == "original" and sem_gate["pode_baixar"] is True

    monkeypatch.setenv(FLAG, "true")
    inicial = estado("dono")
    assert inicial["aprovacao_exigida"] is True
    assert inicial["pode_solicitar"] is True and inicial["pode_baixar"] is False
    assert estado("supervisor")["versao_permitida"] == "parcial"

    sid = solicitar(client, caso).json()["solicitacao_id"]
    proprio = estado("dono")
    assert proprio["pode_solicitar"] is False and proprio["pode_baixar"] is False
    assert proprio["solicitacoes"][0]["proprio"] is True
    assert proprio["solicitacoes"][0]["acoes_permitidas"] == ["revogar"]
    outro = estado("aprovador")["solicitacoes"][0]
    assert outro["proprio"] is False
    assert outro["acoes_permitidas"] == ["aprovar", "recusar", "revogar"]
    assert estado("supervisor")["solicitacoes"] == []
    assert decidir(client, caso, sid).status_code == 200
    assert estado("dono")["pode_baixar"] is True

    caso["doc"].nivel_seguranca = 2
    caso["db"].commit()
    invalida = estado("dono")
    assert invalida["pode_baixar"] is False and invalida["pode_solicitar"] is True
    assert invalida["solicitacoes"][0]["estado"] == "invalidada"

    sid = solicitar(client, caso).json()["solicitacao_id"]
    caso["db"].execute(text(f"UPDATE {TABELA} SET expira_em=:data WHERE solicitacao_id=:id"),
                       {"data": datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1), "id": sid})
    caso["db"].commit()
    expirada = estado("dono")
    assert expirada["pode_baixar"] is False and expirada["pode_solicitar"] is True
    assert expirada["solicitacoes"][0]["estado"] == "expirada"
    assert expirada["solicitacoes"][0]["acoes_permitidas"] == []


def test_parcial_recusa_cargo_lido_antes_da_revalidacao(client, caso, monkeypatch):
    from app.routes import documentos

    monkeypatch.setenv(FLAG, "true")
    # O cargo atual é membro, mas a leitura inicial da rota ficou obsoleta.
    caso["vinc_sup"].cargo_id = caso["cargo_membro"].cargo_id
    caso["db"].commit()
    pedido = solicitar(client, caso, "supervisor", "parcial")
    assert pedido.status_code == 201
    assert decidir(client, caso, pedido.json()["solicitacao_id"]).status_code == 200
    monkeypatch.setattr(documentos, "cargo_na_equipe",
                        lambda *_: {"nivel": 2, "nome": "supervisor"})
    assert acesso(client, caso, "supervisor", "parcial").status_code == 409


def test_parcial_materializa_com_trava_da_aprovacao(client, caso, monkeypatch):
    from app.routes import documentos

    monkeypatch.setenv(FLAG, "true")
    pedido = solicitar(client, caso, "supervisor", "parcial")
    assert pedido.status_code == 201
    assert decidir(client, caso, pedido.json()["solicitacao_id"]).status_code == 200
    original = documentos._entregar_censurado
    observacoes = []

    def verificar_trava(db, request, usuario, doc, *args, **kwargs):
        with fila.travar_documento(caso["db"], doc.doc_id) as livre:
            observacoes.append(livre)
        return original(db, request, usuario, doc, *args, **kwargs)

    monkeypatch.setattr(documentos, "_entregar_censurado", verificar_trava)
    assert acesso(client, caso, "supervisor", "parcial").status_code == 200
    assert observacoes == [False]
