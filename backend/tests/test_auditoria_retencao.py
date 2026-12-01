"""Retencao da trilha de auditoria (#99, #157, #159).

Os registros mais antigos que o prazo (AUDITORIA_RETENCAO_DIAS, padrao 365)
sao apagados automaticamente. O prazo nunca fica abaixo de 180 dias: o Marco
Civil da Internet (Lei 12.965/2014, art. 15) exige guardar os registros de
acesso a aplicacao por pelo menos seis meses.
"""

from datetime import datetime, timedelta

from app.core import retencao_auditoria
from app.core.security import criar_token_jwt
from app.models.log_auditoria import LogAuditoria

AGORA = datetime(2026, 11, 25, 12, 0, 0)


def _evento(db, user_id, team_id, dias_atras):
    evento = LogAuditoria(
        user_id=user_id, team_id=team_id, acao="ver_censurado", ip_origem="1.2.3.4",
        resultado="sucesso", data_hora=AGORA - timedelta(days=dias_atras),
    )
    db.add(evento)
    db.commit()
    return evento.log_id


def _auth(usuario):
    return {"Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email, 'nome': usuario.nome})}"}


# ------------------------------------------------------------ prazo configurado

def test_prazo_padrao_e_de_um_ano(monkeypatch):
    monkeypatch.delenv("AUDITORIA_RETENCAO_DIAS", raising=False)
    assert retencao_auditoria.retencao_dias() == 365


def test_prazo_vem_da_variavel(monkeypatch):
    monkeypatch.setenv("AUDITORIA_RETENCAO_DIAS", "730")
    assert retencao_auditoria.retencao_dias() == 730


def test_prazo_abaixo_de_seis_meses_vira_o_minimo_legal(monkeypatch):
    monkeypatch.setenv("AUDITORIA_RETENCAO_DIAS", "30")
    assert retencao_auditoria.retencao_dias() == 180


def test_prazo_invalido_usa_o_padrao(monkeypatch):
    monkeypatch.setenv("AUDITORIA_RETENCAO_DIAS", "um ano")
    assert retencao_auditoria.retencao_dias() == 365


# ------------------------------------------------------------------- expurgo

def test_expurgo_apaga_so_o_que_passou_do_prazo(seed, monkeypatch):
    monkeypatch.setenv("AUDITORIA_RETENCAO_DIAS", "365")
    db, ana, equipe = seed["db"], seed["usuario"], seed["equipe_a"].team_id
    vencido = _evento(db, ana.user_id, equipe, dias_atras=400)
    no_limite = _evento(db, ana.user_id, equipe, dias_atras=364)
    recente = _evento(db, ana.user_id, equipe, dias_atras=1)

    apagados = retencao_auditoria.expurgar(db, agora=AGORA)

    restantes = {e.log_id for e in db.query(LogAuditoria).all()}
    assert apagados == 1
    assert vencido not in restantes
    assert {no_limite, recente} <= restantes


def test_expurgo_sem_nada_vencido_nao_apaga_nada(seed):
    db, ana = seed["db"], seed["usuario"]
    _evento(db, ana.user_id, seed["equipe_a"].team_id, dias_atras=10)

    assert retencao_auditoria.expurgar(db, agora=AGORA) == 0
    assert db.query(LogAuditoria).count() == 1


def test_expurgo_respeita_o_minimo_legal_mesmo_com_prazo_curto(seed, monkeypatch):
    # Pediram 30 dias, mas o registro de 100 dias ainda esta dentro dos 180.
    monkeypatch.setenv("AUDITORIA_RETENCAO_DIAS", "30")
    db, ana = seed["db"], seed["usuario"]
    _evento(db, ana.user_id, seed["equipe_a"].team_id, dias_atras=100)

    assert retencao_auditoria.expurgar(db, agora=AGORA) == 0


def test_expurgo_nunca_levanta_excecao(monkeypatch):
    class BancoQuebrado:
        def query(self, *args, **kwargs):
            raise RuntimeError("banco fora do ar")

        def rollback(self):
            pass

    assert retencao_auditoria.expurgar(BancoQuebrado(), agora=AGORA) == 0


# ----------------------------------------------------------------- agendamento

def test_intervalo_padrao_e_diario(monkeypatch):
    monkeypatch.delenv("AUDITORIA_EXPURGO_INTERVALO_HORAS", raising=False)
    assert retencao_auditoria.intervalo_horas() == 24


def test_intervalo_zero_desliga_o_agendamento(monkeypatch):
    monkeypatch.setenv("AUDITORIA_EXPURGO_INTERVALO_HORAS", "0")
    assert retencao_auditoria.intervalo_horas() == 0
    assert retencao_auditoria.iniciar_agendamento() is False


def test_ciclo_do_agendamento_roda_o_expurgo_com_sessao_propria(seed, monkeypatch):
    db, ana = seed["db"], seed["usuario"]
    _evento(db, ana.user_id, seed["equipe_a"].team_id, dias_atras=1000)

    fechadas = []

    class SessaoDeTeste:
        def __init__(self):
            self._db = db

        def __getattr__(self, nome):
            return getattr(self._db, nome)

        def close(self):
            fechadas.append(True)

    monkeypatch.setattr(retencao_auditoria, "SessionLocal", SessaoDeTeste)

    assert retencao_auditoria.rodar_uma_vez() == 1
    assert fechadas == [True]
    assert db.query(LogAuditoria).count() == 0


# --------------------------------------------------------- consulta e tela

def test_consulta_informa_o_prazo_de_retencao(client, seed, monkeypatch):
    monkeypatch.setenv("AUDITORIA_RETENCAO_DIAS", "400")

    resp = client.get("/auditoria", headers=_auth(seed["usuario"]))

    assert resp.status_code == 200, resp.text
    assert resp.json()["retencao_dias"] == 400


def test_tela_mostra_o_prazo_de_retencao():
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[2]
    html = (raiz / "frontend/html/auditoria/historico.html").read_text(encoding="utf-8")
    js = (raiz / "frontend/js/auditoria/historico.js").read_text(encoding="utf-8")
    assert 'id="retencaoAviso"' in html
    assert "retencao_dias" in js
