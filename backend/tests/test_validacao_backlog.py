"""Validacao de backlog com dados sinteticos, sem servico externo.

A API e o scanner real sao exercitados em SQLite e pastas temporarias do
conftest. Nao habilita Gemini, NER nem conecta ao banco publicado.
"""

import csv
import io
from datetime import datetime, timedelta

import pdfplumber
import pytest

from app.core.security import criar_token_jwt
from app.models.log_auditoria import LogAuditoria
from app.models.usuario_equipe import UsuarioEquipe
from scanner.scanner import DocumentScanner, configuracoes_regex
from tests.conftest import gerar_pdf_texto

CPF = "123.456.789-09"  # numero sintetico de teste
EMAIL = "demo@example.invalid"
PDF = gerar_pdf_texto(["RELATORIO FICTICIO SAFEMASK", f"CPF: {CPF}", f"Email: {EMAIL}"])


def _auth(usuario):
    return {"Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email})}"}


def test_csv_periodo_inclusivo_e_isolado(client, seed):
    """#150: periodo inclusivo, ordem e equipe permitida no CSV de auditoria."""
    db, usuario = seed["db"], seed["usuario"]
    base = datetime(2026, 1, 10, 12)
    for minutos, equipe in [
        (-1, seed["equipe_a"]),
        (0, seed["equipe_a"]),
        (10, seed["equipe_a"]),
        (11, seed["equipe_a"]),
        (5, seed["equipe_b"]),  # Ana nao pode auditar a equipe B.
    ]:
        db.add(LogAuditoria(
            user_id=usuario.user_id,
            team_id=equipe.team_id,
            acao="ver_censurado",
            ip_origem="192.0.2.1",
            data_hora=base + timedelta(minutes=minutos),
        ))
    db.commit()
    params = {"data_inicio": base.isoformat(), "data_fim": (base + timedelta(minutes=10)).isoformat()}
    resposta = client.get("/auditoria/exportar", params=params, headers=_auth(usuario))
    assert resposta.status_code == 200
    linhas = list(csv.reader(io.StringIO(resposta.content.decode("utf-8-sig")), delimiter=";"))
    assert [linha[1] for linha in linhas[1:]] == [
        "2026-01-10T12:10:00+00:00", "2026-01-10T12:00:00+00:00",
    ]
    assert all(linha[6] == seed["equipe_a"].nome for linha in linhas[1:])
    consulta = client.get("/auditoria", params=params, headers=_auth(usuario))
    assert consulta.status_code == 200
    assert consulta.json()["total"] == 2
    assert client.get(
        "/auditoria/exportar",
        params={"data_inicio": params["data_fim"], "data_fim": params["data_inicio"]},
        headers=_auth(usuario),
    ).status_code == 400


def test_dashboard_documentos_recentes_e_niveis(client, seed, documento):
    """#113/#147: oito recentes em ordem, nivel visivel e escopo de equipes."""
    db = seed["db"]
    base = datetime(2026, 1, 10, 12)
    for indice in range(10):
        db.add(documento(
            seed["user_team_a"],
            nome_original=f"Demo {indice}",
            hash_documento=f"demo-{indice}",
            criado_em=base + timedelta(minutes=indice),
            nivel_seguranca=4 if indice in (1, 9) else 1,
        ))
    vinculo_externo = db.query(UsuarioEquipe).filter_by(
        user_id=seed["usuario_globex"].user_id, team_id=seed["equipe_globex"].team_id,
    ).one()
    db.add(documento(
        vinculo_externo.user_team_id, nome_original="Externo",
        hash_documento="externo", criado_em=base + timedelta(days=1),
        nivel_seguranca=4,
    ))
    db.commit()
    resposta = client.get("/dashboard/overview", headers=_auth(seed["usuario"]))
    assert resposta.status_code == 200
    corpo = resposta.json()
    recentes = corpo["documentos_recentes"]
    assert [d["nome_original"] for d in recentes] == [f"Demo {i}" for i in range(9, 1, -1)]
    assert recentes[0]["nivel_seguranca"] == 4
    assert corpo["metrics"]["documentos_nivel_alto"] == 2
    assert corpo["metrics"]["total_documentos"] == 10


def _scanner_local(monkeypatch):
    from app.routes import documentos

    scanner = DocumentScanner.__new__(DocumentScanner)
    scanner.ia = None
    scanner.regex_config = configuracoes_regex()
    monkeypatch.setattr(documentos, "get_scanner", lambda: scanner)
    return scanner


def _caixa_normalizada(pdf_bytes, valor):
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        pagina = pdf.pages[0]
        achado = pagina.search(valor)[0]
        return (
            achado["x0"] / pagina.width, achado["top"] / pagina.height,
            achado["x1"] / pagina.width, achado["bottom"] / pagina.height,
        )


def _fracao_escura(pdf_bytes, caixa):
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        imagem = pdf.pages[0].to_image(resolution=150).original.convert("L")
        x0, y0, x1, y1 = caixa
        recorte = imagem.crop((
            int(x0 * imagem.width), int(y0 * imagem.height),
            int(x1 * imagem.width), int(y1 * imagem.height),
        ))
        histograma = recorte.histogram()
        return sum(histograma[:100]) / sum(histograma)


def _sem_camada_de_texto(pdf_bytes):
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        assert pdf.pages
        assert all(not pagina.extract_text().strip() for pagina in pdf.pages)
        assert all(not pagina.chars for pagina in pdf.pages)


def test_pdf_textual_por_cargo_sem_camada_sensivel(client, seed, monkeypatch):
    """#284: mascara real de PDF textual, tres cargos e extracao de texto."""
    _scanner_local(monkeypatch)
    monkeypatch.setenv("SAFEMASK_NIVEL_MIN_DESCENSURA", "3")
    usuario, equipe = seed["usuario"], seed["equipe_b"]
    db = seed["db"]
    headers = _auth(usuario)
    envio = client.post(
        "/documentos/upload",
        data={"titulo": "Demo ficticia", "nivel_seguranca": "1", "teams": f"[{equipe.team_id}]"},
        files={"file": ("demo.pdf", PDF, "application/pdf")},
        headers=headers,
    )
    assert envio.status_code == 201, envio.text
    doc_id = envio.json()["doc_id"]
    cpf = _caixa_normalizada(PDF, CPF)
    email = _caixa_normalizada(PDF, EMAIL)
    original_email = _fracao_escura(PDF, email)
    censurado = client.get(f"/documentos/censurados/{doc_id}/arquivo", headers=headers)
    assert censurado.status_code == 200
    _sem_camada_de_texto(censurado.content)
    assert CPF.encode() not in censurado.content
    assert EMAIL.encode() not in censurado.content
    assert _fracao_escura(censurado.content, cpf) > _fracao_escura(PDF, cpf) + 0.15
    # RF-019: o marcador branco **@** ocupa parte da tarja preta.
    assert _fracao_escura(censurado.content, email) > max(0.75, original_email + 0.15)

    membro = client.get(f"/documentos/{doc_id}/parcial", headers=headers)
    assert membro.status_code == 200
    _sem_camada_de_texto(membro.content)
    assert _fracao_escura(membro.content, cpf) > 0.9
    assert _fracao_escura(membro.content, email) > max(0.75, original_email + 0.15)
    assert client.get(f"/documentos/{doc_id}/original", headers=headers).status_code == 403

    vinculo = db.query(UsuarioEquipe).filter_by(user_id=usuario.user_id, team_id=equipe.team_id).one()
    vinculo.cargo_id = seed["cargo_supervisor"].cargo_id
    db.commit()
    supervisor = client.get(f"/documentos/{doc_id}/parcial", headers=headers)
    assert supervisor.status_code == 200
    _sem_camada_de_texto(supervisor.content)
    assert _fracao_escura(supervisor.content, cpf) > 0.9
    assert _fracao_escura(supervisor.content, email) < original_email + 0.15
    assert client.get(f"/documentos/{doc_id}/original", headers=headers).status_code == 403

    vinculo.cargo_id = seed["cargo_lider"].cargo_id
    db.commit()
    lider = client.get(f"/documentos/{doc_id}/parcial", headers=headers)
    assert lider.status_code == 200
    assert lider.content == PDF
    assert client.get(f"/documentos/{doc_id}/original", headers=headers).content == PDF


@pytest.mark.parametrize("caixas", [
    {0: [([-20, -20, -10, -10], "pdf")]},
    {99: [([10, 10, 100, 20], "pdf")]},
])
def test_parcial_sem_caixa_valida_nao_gera_arquivo(tmp_path, caixas):
    """#284: nenhuma mascara aplicavel nao pode gerar copia sem tarja."""
    from scanner.scanner import NenhumaMascaraAplicavel

    origem = tmp_path / "original.pdf"
    origem.write_bytes(PDF)
    scanner = DocumentScanner.__new__(DocumentScanner)
    with pytest.raises(NenhumaMascaraAplicavel):
        scanner.gerar_pdf_parcial(str(origem), caixas, tmp_path, "parcial.pdf")
    assert not (tmp_path / "parcial.pdf").exists()


def test_pdf_digitalizado_com_posicoes_ocr_simuladas(client, seed, monkeypatch):
    """#284: PDF so imagem, caixas em pixels do OCR simuladas deterministicamente."""
    from PIL import Image, ImageDraw, ImageFont

    from app.models.dado_sensivel import DadoSensivel

    _scanner_local(monkeypatch)
    monkeypatch.setenv("SAFEMASK_NIVEL_MIN_DESCENSURA", "3")
    imagem = Image.new("RGB", (1000, 600), "white")
    desenho = ImageDraw.Draw(imagem)
    fonte = ImageFont.load_default(size=30)
    palavras = [CPF, EMAIL]
    posicoes = []
    for palavra, ponto in zip(palavras, [(100, 100), (100, 250)], strict=True):
        desenho.text(ponto, palavra, font=fonte, fill="black")
        posicoes.append(desenho.textbbox(ponto, palavra, font=fonte))
    buf = io.BytesIO()
    imagem.save(buf, format="PDF", resolution=150)
    original = buf.getvalue()
    _sem_camada_de_texto(original)

    def ocr_simulado(raster):
        # O OCR de producao recebe a pagina ja renderizada a 150 dpi.
        assert abs(raster.width - imagem.width) <= 1
        assert abs(raster.height - imagem.height) <= 1
        return f"CPF: {CPF}\nEmail: {EMAIL}", {
            "text": palavras,
            "left": [p[0] for p in posicoes],
            "top": [p[1] for p in posicoes],
            "width": [p[2] - p[0] for p in posicoes],
            "height": [p[3] - p[1] for p in posicoes],
        }

    monkeypatch.setattr("scanner.scanner._ocr", ocr_simulado)
    usuario, equipe = seed["usuario"], seed["equipe_b"]
    headers = _auth(usuario)
    resp = client.post(
        "/documentos/upload",
        data={"titulo": "Imagem ficticia", "nivel_seguranca": "1", "teams": f"[{equipe.team_id}]"},
        files={"file": ("imagem.pdf", original, "application/pdf")},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    doc_id = resp.json()["doc_id"]
    itens = seed["db"].query(DadoSensivel).filter_by(doc_id=doc_id).all()
    assert {(v.tipo_entidade, v.espaco_coordenadas) for v in itens} == {("CPF", "pixel"), ("EMAIL", "pixel")}
    parcial = client.get(f"/documentos/{doc_id}/parcial", headers=headers)
    assert parcial.status_code == 200
    _sem_camada_de_texto(parcial.content)
    for x0, y0, x1, y1 in posicoes:
        caixa = (x0 / imagem.width, y0 / imagem.height, x1 / imagem.width, y1 / imagem.height)
        assert _fracao_escura(original, caixa) < 0.6
        assert _fracao_escura(parcial.content, caixa) > 0.9


def test_schema_perfis_vinculos_e_equipes(seed):
    """#188/#189: catalogo de cargos e vinculos preservam papeis por equipe."""
    from sqlalchemy import inspect

    from app.models.cargo import Cargo

    db = seed["db"]
    schema = inspect(db.bind)
    assert {"organizacao", "usuario", "cargo", "equipe", "usuario_equipe"} <= set(schema.get_table_names())
    assert {(c.nome, c.nivel) for c in db.query(Cargo).all()} == {
        ("membro", 1), ("supervisor", 2), ("lider", 3),
    }
    fk_vinculo = {
        (tuple(fk["constrained_columns"]), fk["referred_table"])
        for fk in schema.get_foreign_keys("usuario_equipe")
    }
    assert fk_vinculo == {
        (("user_id",), "usuario"), (("team_id",), "equipe"), (("cargo_id",), "cargo"),
    }
    assert any(
        set(c["column_names"]) == {"user_id", "team_id"}
        for c in schema.get_unique_constraints("usuario_equipe")
    )
    vinculos = db.query(UsuarioEquipe).filter_by(user_id=seed["usuario"].user_id).all()
    niveis = {c.cargo_id: c.nivel for c in db.query(Cargo).all()}
    assert {v.equipe.nome: niveis[v.cargo_id] for v in vinculos} == {"Equipe A": 3, "Equipe B": 1}
    assert all(v.equipe.organizacao_id == v.usuario.organizacao_id for v in vinculos)
