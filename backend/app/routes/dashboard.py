import csv
import io
from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core import tenancy
from app.core.audit import RESULTADO_NEGADO
from app.core.comprovante import gerar_pdf
from app.core.current_user import get_current_user
from app.core.datas import iso_utc
from app.core.politica_niveis import ROTULOS
from app.database import get_db
from app.models.dado_sensivel import DadoSensivel
from app.models.documentos import Documento
from app.models.equipe import Equipe
from app.models.log_auditoria import LogAuditoria
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe
from app.routes.auditoria import equipes_auditaveis, filtros_contexto_organizacao

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])
DIAS_NEGADOS = 30
MESES_PADRAO, MESES_MAXIMO = 6, 24
NIVEL_MAXIMO = 4


def _equipes(db: Session, usuario: Usuario, team_id: int | None):
    org = tenancy.exigir_organizacao(usuario)
    disponiveis = (db.query(Equipe.team_id, Equipe.nome)
                   .join(UsuarioEquipe, UsuarioEquipe.team_id == Equipe.team_id)
                   .filter(UsuarioEquipe.user_id == usuario.user_id, Equipe.organizacao_id == org)
                   .distinct().order_by(Equipe.nome, Equipe.team_id).all())
    selecionadas = [e for e in disponiveis if team_id is None or e.team_id == team_id]
    if team_id is not None and not selecionadas:
        raise HTTPException(403, "Voce nao tem permissao para consultar os indicadores desta equipe.")
    return disponiveis, selecionadas


def _periodo(inicio: date | None, fim: date | None):
    if inicio is None and fim is None:
        return None
    if inicio is None or fim is None or inicio > fim:
        raise HTTPException(400, "Informe um periodo inicial e final validos.")
    if (fim.year - inicio.year) * 12 + fim.month - inicio.month + 1 > MESES_MAXIMO:
        raise HTTPException(400, "O periodo deve abranger, no maximo, 24 meses.")
    # Datas do banco são UTC sem fuso; recorte inclui a data final inteira.
    return datetime.combine(inicio, time.min), datetime.combine(fim, time.max)


def _filtros(team_ids, periodo, organizacao_id):
    # O escopo de equipes já foi autorizado em _equipes. Além disso, o dono
    # do vínculo do documento deve pertencer à organização do solicitante.
    filtros = [UsuarioEquipe.team_id.in_(team_ids), Documento.ativo.is_(True),
               UsuarioEquipe.usuario.has(Usuario.organizacao_id == organizacao_id)]
    if periodo:
        filtros += [Documento.criado_em >= periodo[0], Documento.criado_em <= periodo[1]]
    return filtros


def _listar_docs(db, filtros, prioritarios=False):
    q = (db.query(Documento, Equipe.nome)
         .join(UsuarioEquipe, UsuarioEquipe.user_team_id == Documento.user_team_id)
         .join(Equipe, Equipe.team_id == UsuarioEquipe.team_id).filter(*filtros))
    if prioritarios:
        q = q.filter(Documento.nivel_seguranca >= 3).order_by(Documento.nivel_seguranca.desc())
    return [{"doc_id": doc.doc_id, "nome_original": doc.nome_original, "extensao": doc.extensao,
             "nivel_seguranca": doc.nivel_seguranca, "status_processamento": doc.status_processamento,
             "equipe_nome": nome, "criado_em": iso_utc(doc.criado_em)}
            for doc, nome in q.order_by(Documento.criado_em.desc(), Documento.doc_id.desc()).limit(8).all()]


@router.get("/overview", response_model=dict)
def get_dashboard_overview(
    team_id: int | None = None, data_inicio: date | None = None, data_fim: date | None = None,
    db: Session = Depends(get_db), current_user: Usuario = Depends(get_current_user),
):
    disponiveis, equipes = _equipes(db, current_user, team_id)
    filtros = _filtros([e.team_id for e in equipes], _periodo(data_inicio, data_fim),
                      current_user.organizacao_id)
    contagens = dict(db.query(UsuarioEquipe.team_id, func.count(Documento.doc_id))
                    .join(Documento, Documento.user_team_id == UsuarioEquipe.user_team_id)
                    .filter(*filtros).group_by(UsuarioEquipe.team_id).all())
    equipe_rows = sorted(({"team_id": e.team_id, "nome": e.nome, "documentos": contagens.get(e.team_id, 0)}
                          for e in equipes), key=lambda r: (-r["documentos"], r["nome"], r["team_id"]))
    total, censurados, media, alto = (db.query(
        func.count(Documento.doc_id),
        func.sum(case((Documento.status_processamento == "CONCLUIDO", 1), else_=0)),
        func.avg(Documento.nivel_seguranca),
        func.sum(case((Documento.nivel_seguranca >= NIVEL_MAXIMO, 1), else_=0)))
        .join(UsuarioEquipe, UsuarioEquipe.user_team_id == Documento.user_team_id).filter(*filtros).one())
    censurados = int(censurados or 0)
    return {
        "usuario": {"user_id": current_user.user_id, "nome": current_user.nome, "email": current_user.email},
        "metrics": {
            "total_equipes": len(equipes), "total_documentos": int(total),
            "documentos_censurados": censurados, "taxa_censura": round(censurados / total * 100, 1) if total else 0,
            "media_nivel_seguranca": round(float(media or 0), 2), "documentos_nivel_alto": int(alto or 0),
        },
        "equipes": equipe_rows,
        "equipes_disponiveis": [{"team_id": e.team_id, "nome": e.nome} for e in disponiveis],
        "documentos_recentes": _listar_docs(db, filtros),
        "documentos_prioritarios": _listar_docs(db, filtros, prioritarios=True),
    }


def _janela(periodo, meses):
    if periodo:
        inicio, fim = periodo
        primeiro, ultimo = inicio.year * 12 + inicio.month - 1, fim.year * 12 + fim.month - 1
    else:
        hoje = datetime.now(UTC)
        ultimo = hoje.year * 12 + hoje.month - 1
        primeiro = ultimo - meses + 1
    return [(c // 12, c % 12 + 1) for c in range(primeiro, ultimo + 1)]


def _por_equipe(db, equipes, periodo, janela, organizacao_id):
    # Cada equipe conserva meses sem documentos para a evolução temporal.
    series = {e.team_id: {
        f"{ano:04d}-{mes:02d}": {"documentos": 0, "tarjas": 0, "censurados": 0, "nivel_alto": 0}
        for ano, mes in janela} for e in equipes}
    filtros = _filtros(list(series), periodo, organizacao_id)
    if periodo is None:
        filtros.append(Documento.criado_em >= datetime(janela[0][0], janela[0][1], 1))
    if series:
        docs = (db.query(UsuarioEquipe.team_id, Documento.doc_id, Documento.criado_em,
                         Documento.status_processamento, Documento.nivel_seguranca,
                         func.count(DadoSensivel.sensivel_id))
                .join(Documento, Documento.user_team_id == UsuarioEquipe.user_team_id)
                .outerjoin(DadoSensivel, DadoSensivel.doc_id == Documento.doc_id).filter(*filtros)
                .group_by(UsuarioEquipe.team_id, Documento.doc_id, Documento.criado_em,
                          Documento.status_processamento, Documento.nivel_seguranca).all())
        for team_id, _doc_id, criado, estado, nivel, tarjas in docs:
            chave = criado.strftime("%Y-%m") if criado else None
            if chave in series[team_id]:
                item = series[team_id][chave]
                item["documentos"] += 1
                item["tarjas"] += int(tarjas)
                item["censurados"] += int(estado == "CONCLUIDO")
                item["nivel_alto"] += int(nivel is not None and nivel >= NIVEL_MAXIMO)
    return [{"team_id": e.team_id, "nome": e.nome,
             "por_mes": [{"mes": chave, **valores} for chave, valores in series[e.team_id].items()]}
            for e in equipes]


@router.get("/conformidade", response_model=dict)
def obter_conformidade(
    meses: int = MESES_PADRAO, team_id: int | None = None,
    data_inicio: date | None = None, data_fim: date | None = None,
    db: Session = Depends(get_db), current_user: Usuario = Depends(get_current_user),
):
    """Sem período explícito, preserva histórico por tipo, série mensal e negados em 30 dias."""
    meses = min(max(int(MESES_PADRAO if meses is None else meses), 1), MESES_MAXIMO)
    _, equipes = _equipes(db, current_user, team_id)
    ids = [e.team_id for e in equipes]
    periodo = _periodo(data_inicio, data_fim)
    janela = _janela(periodo, meses)
    tipos = (db.query(DadoSensivel.tipo_entidade, func.count(DadoSensivel.sensivel_id))
             .join(Documento, Documento.doc_id == DadoSensivel.doc_id)
             .join(UsuarioEquipe, UsuarioEquipe.user_team_id == Documento.user_team_id)
             .filter(*_filtros(ids, periodo, current_user.organizacao_id))
             .group_by(DadoSensivel.tipo_entidade).all()) if ids else []
    tarjas_por_tipo = sorted(({"tipo": t, "rotulo": ROTULOS.get(t, t), "quantidade": int(n)} for t, n in tipos),
                            key=lambda t: (-t["quantidade"], t["rotulo"]))
    por_equipe = _por_equipe(db, equipes, periodo, janela, current_user.organizacao_id)
    contagens = {f"{ano:04d}-{mes:02d}": {"documentos": 0, "tarjas": 0} for ano, mes in janela}
    for equipe in por_equipe:
        for item in equipe["por_mes"]:
            for campo in ("documentos", "tarjas"):
                contagens[item["mes"]][campo] += item[campo]
    auditaveis = sorted(set(ids).intersection(equipes_auditaveis(db, current_user)))
    dias = (data_fim - data_inicio).days + 1 if periodo else DIAS_NEGADOS
    negados = {"visivel": bool(auditaveis), "dias": dias, "total": 0, "por_acao": []}
    if auditaveis:
        desde = periodo[0] if periodo else datetime.now(UTC).replace(tzinfo=None) - timedelta(days=DIAS_NEGADOS)
        filtros = [LogAuditoria.team_id.in_(auditaveis), LogAuditoria.resultado == RESULTADO_NEGADO,
                   LogAuditoria.data_hora >= desde,
                   *filtros_contexto_organizacao(current_user.organizacao_id)]
        if periodo:
            filtros.append(LogAuditoria.data_hora <= periodo[1])
        linhas = db.query(LogAuditoria.acao, func.count(LogAuditoria.log_id)).filter(*filtros).group_by(
            LogAuditoria.acao).all()
        negados["por_acao"] = sorted(({"acao": a, "quantidade": int(n)} for a, n in linhas),
                                    key=lambda item: (-item["quantidade"], item["acao"]))
        negados["total"] = sum(n["quantidade"] for n in negados["por_acao"])
    return {"meses": len(janela), "tarjas_por_tipo": tarjas_por_tipo, "por_equipe": por_equipe,
            "por_mes": [{"mes": chave, **valores} for chave, valores in contagens.items()], "negados": negados}


def _relatorio(db, usuario, team_id, inicio, fim):
    _, equipes = _equipes(db, usuario, team_id)
    periodo = _periodo(inicio, fim)
    return _por_equipe(db, equipes, periodo, _janela(periodo, MESES_PADRAO), usuario.organizacao_id)


def _nome_csv(nome):
    texto = str(nome).replace("\r", " ").replace("\n", " ").replace("\x00", "")
    return "'" + texto if texto.startswith("\t") or texto.lstrip().startswith(("=", "+", "-", "@")) else texto


def _download(content, formato, media):
    return Response(content=content, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="relatorio-safemask.{formato}"',
                             "Cache-Control": "no-store"})


@router.get("/relatorios/csv")
def exportar_csv(data_inicio: date, data_fim: date, team_id: int | None = None,
                 db: Session = Depends(get_db), current_user: Usuario = Depends(get_current_user)):
    por_equipe = _relatorio(db, current_user, team_id, data_inicio, data_fim)
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";")
    escritor.writerow(["ID da equipe", "Equipe", "Início (UTC)", "Fim (UTC)", "Mês (UTC)",
                       "Documentos", "Censurados", "Documentos nível 4", "Tarjas"])
    for equipe in por_equipe:
        for item in equipe["por_mes"]:
            escritor.writerow([equipe["team_id"], _nome_csv(equipe["nome"]), data_inicio.isoformat(),
                               data_fim.isoformat(), item["mes"], item["documentos"], item["censurados"],
                               item["nivel_alto"], item["tarjas"]])
    return _download(("\ufeff" + saida.getvalue()).encode("utf-8"), "csv", "text/csv; charset=utf-8")


def _resumo(itens):
    totais = {campo: sum(i[campo] for i in itens) for campo in ("documentos", "censurados", "nivel_alto", "tarjas")}
    taxa = round(totais["censurados"] / totais["documentos"] * 100, 1) if totais["documentos"] else 0
    return [f"Documentos: {totais['documentos']}", f"Censurados: {totais['censurados']} ({taxa}%)",
            f"Documentos de nível máximo (4): {totais['nivel_alto']}", f"Tarjas: {totais['tarjas']}"]


@router.get("/relatorios/pdf")
def exportar_pdf(data_inicio: date, data_fim: date, team_id: int | None = None,
                 db: Session = Depends(get_db), current_user: Usuario = Depends(get_current_user)):
    por_equipe = _relatorio(db, current_user, team_id, data_inicio, data_fim)
    secoes = [
        ("Período e escopo", [f"{data_inicio.isoformat()} a {data_fim.isoformat()} (UTC, inclusive)",
                            f"Equipes consideradas: {len(por_equipe)}"]),
        ("Indicadores consolidados", _resumo([i for e in por_equipe for i in e["por_mes"]])),
    ]
    for equipe in por_equipe:
        nome = " ".join(equipe["nome"].split())
        secoes.append((f"Equipe #{equipe['team_id']} - {nome}", _resumo(equipe["por_mes"])))
    secoes.append(("Limites", ["Contagens de documentos e achados registrados não comprovam anonimização "
                              "irreversível, conformidade regulatória nem ausência de dados sensíveis.",
                              "Taxa de censura: documentos com processamento concluído no recorte."]))
    return _download(gerar_pdf("Resumo executivo - SafeMask", secoes, "SafeMask - relatório analítico"),
                     "pdf", "application/pdf")
