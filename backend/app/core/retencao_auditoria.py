"""Retencao da trilha de auditoria (LGPD).

A trilha (`log_auditoria`) guarda quem fez o que, de qual IP e quando. Isso e
dado pessoal: pela LGPD (art. 6, III e art. 15) ele nao pode ficar guardado
para sempre, so pelo tempo necessario. Por outro lado, o Marco Civil da
Internet (Lei 12.965/2014, art. 15) obriga quem oferece uma aplicacao a
guardar os registros de acesso por pelo menos seis meses.

Regra adotada:

- os registros mais antigos que `AUDITORIA_RETENCAO_DIAS` (padrao 365) sao
  apagados de vez (expurgo);
- o prazo nunca fica abaixo de 180 dias, o minimo legal; valor menor vira
  180 e o log avisa;
- o expurgo roda quando a API sobe e depois a cada
  `AUDITORIA_EXPURGO_INTERVALO_HORAS` (padrao 24; 0 desliga o agendamento).
  Tambem pode ser rodado a mao: `python -m app.tarefas.expurgar_auditoria`.

Nunca levanta excecao: falhar o expurgo nao pode derrubar a API.
"""

import os
import threading
from datetime import datetime, timedelta

from app.core.logs_operacionais import emitir_operacional
from app.database import SessionLocal
from app.models.log_auditoria import LogAuditoria

VARIAVEL_RETENCAO = "AUDITORIA_RETENCAO_DIAS"
VARIAVEL_INTERVALO = "AUDITORIA_EXPURGO_INTERVALO_HORAS"
RETENCAO_PADRAO_DIAS = 365
# Marco Civil da Internet, art. 15: seis meses de guarda obrigatoria.
RETENCAO_MINIMA_DIAS = 180
INTERVALO_PADRAO_HORAS = 24

_parar = threading.Event()
_thread: threading.Thread | None = None


def _inteiro(variavel: str, padrao: int) -> int:
    bruto = os.getenv(variavel, "").strip()
    if not bruto:
        return padrao
    try:
        return int(bruto)
    except ValueError:
        emitir_operacional("configuracao_retencao_auditoria_invalida", "erro")
        return padrao


def retencao_dias() -> int:
    """Dias que um registro fica na trilha antes de ser apagado."""
    dias = _inteiro(VARIAVEL_RETENCAO, RETENCAO_PADRAO_DIAS)
    if dias < RETENCAO_MINIMA_DIAS:
        emitir_operacional("retencao_auditoria_abaixo_minimo", "erro")
        return RETENCAO_MINIMA_DIAS
    return dias


def intervalo_horas() -> int:
    """De quantas em quantas horas o expurgo roda; 0 desliga o agendamento."""
    return max(0, _inteiro(VARIAVEL_INTERVALO, INTERVALO_PADRAO_HORAS))


def expurgar(db, agora: datetime | None = None) -> int:
    """Apaga os registros mais antigos que o prazo; devolve quantos saíram.

    `data_hora` e gravada em UTC sem fuso (padrao do projeto), entao a
    comparacao tambem usa UTC sem fuso.
    """
    agora = agora or datetime.utcnow()
    limite = agora - timedelta(days=retencao_dias())
    try:
        apagados = (
            db.query(LogAuditoria)
            .filter(LogAuditoria.data_hora < limite)
            .delete(synchronize_session=False)
        )
        db.commit()
    except Exception:
        emitir_operacional("expurgar_auditoria", "erro")
        try:
            db.rollback()
        except Exception:
            pass
        return 0
    if apagados:
        emitir_operacional("expurgar_auditoria")
    return apagados


def rodar_uma_vez() -> int:
    """Um ciclo do expurgo, com sessao propria (roda fora de uma requisicao)."""
    db = SessionLocal()
    try:
        return expurgar(db)
    finally:
        db.close()


def _laco(intervalo: int) -> None:
    while not _parar.is_set():
        rodar_uma_vez()
        _parar.wait(intervalo * 3600)


def iniciar_agendamento() -> bool:
    """Roda o expurgo agora e depois a cada intervalo, numa thread de fundo.

    Devolve False quando o agendamento esta desligado (intervalo 0) ou ja
    estava rodando.
    """
    global _thread
    intervalo = intervalo_horas()
    if intervalo == 0:
        emitir_operacional("expurgo_auditoria_desligado")
        return False
    if _thread is not None and _thread.is_alive():
        return False
    _parar.clear()
    _thread = threading.Thread(target=_laco, args=(intervalo,), name="expurgo-auditoria", daemon=True)
    _thread.start()
    return True


def parar_agendamento() -> None:
    _parar.set()
