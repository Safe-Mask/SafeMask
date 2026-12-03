"""Regressão #284: página com texto e imagem requer duas fontes de detecção."""
import io
import json
from pathlib import Path

import pdfplumber
import pytest

from app.core.security import criar_token_jwt
from app.models.dado_sensivel import DadoSensivel
from app.models.documentos import Documento
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe
from scanner.coordenadas import ESPACO_PDF, ESPACO_PIXEL
from scanner.scanner import (
    DocumentScanner,
    NenhumaMascaraAplicavel,
    OcrIndisponivel,
    configuracoes_regex,
)
from tests.test_gemini_demo import tesseract_portugues  # noqa: F401

AMOSTRA = Path(__file__).resolve().parents[1] / "scanner" / "fixtures" / "hibrido-regressao.pdf"
CAIXAS = [(104, 251, 206, 297), (252, 251, 420, 297),
          (460, 27, 532, 53), (545, 29, 636, 53)]


def _scanner():
    s = DocumentScanner.__new__(DocumentScanner)
    s.ia = None
    s.regex_config = configuracoes_regex()
    return s


def _auth(u):
    return {"Authorization": f"Bearer {criar_token_jwt({'sub': u.email})}"}


def _verificar_tarjas(conteudo, caixas=CAIXAS, ausentes=("CRM 12345", "CRM 67890")):
    import pytesseract

    with pdfplumber.open(io.BytesIO(conteudo)) as pdf:
        page = pdf.pages[0]
        assert not page.extract_text().strip() and not page.chars
        im = page.to_image(resolution=150).original.convert("L")
        for x0, y0, x1, y1 in caixas:
            h = im.crop((round(x0 * im.width / 1500), round(y0 * im.height / 750),
                         round(x1 * im.width / 1500), round(y1 * im.height / 750))).histogram()
            assert sum(h[:100]) / sum(h) > .95
        texto = pytesseract.image_to_string(im, lang="por")
        for valor in ausentes:
            assert valor not in texto
        return texto


@pytest.mark.usefixtures("tesseract_portugues")
def test_hibrido_analise_upload_parcial_e_original(client, seed, monkeypatch):
    from app.routes import documentos

    monkeypatch.setattr(documentos, "get_scanner", _scanner)
    monkeypatch.delenv("SAFEMASK_EXIGIR_APROVACAO_DESMASCARAMENTO", raising=False)
    monkeypatch.delenv("SAFEMASK_NIVEL_MIN_DESCENSURA", raising=False)
    monkeypatch.setenv("SAFEMASK_INTEGRIDADE_ESTRITA", "true")
    db = seed["db"]
    supervisor = Usuario(nome="Supervisor fictício", email="hibrido@example.invalid", senha_hash="x",
                         organizacao_id=seed["organizacao"].organizacao_id)
    db.add(supervisor)
    db.flush()
    db.add(UsuarioEquipe(user_id=supervisor.user_id, team_id=seed["equipe_a"].team_id,
                         cargo_id=seed["cargo_supervisor"].cargo_id))
    db.commit()
    auth = _auth(seed["usuario"])
    dados = AMOSTRA.read_bytes()
    arquivos = {"file": ("misto.pdf", dados, "application/pdf")}
    analise = client.post("/documentos/analisar", headers=auth, files=arquivos)
    assert analise.status_code == 200
    achados = analise.json()["achados"]
    assert len(achados) == 2
    assert {a["tipo"] for a in achados} == {"CRM"}
    assert len({a["id"] for a in achados}) == 2
    assert all(a["ocorrencias"] == 1 for a in achados)
    assert "12345" not in analise.text and "67890" not in analise.text
    resposta = client.post("/documentos/upload", headers=auth, files=arquivos,
                           data={"titulo": "Misto", "nivel_seguranca": "1",
                                 "teams": json.dumps([seed["equipe_a"].team_id])})
    assert resposta.status_code == 201, resposta.text
    doc_id = resposta.json()["doc_id"]
    itens = db.query(DadoSensivel).filter_by(doc_id=doc_id).all()
    assert {i.espaco_coordenadas for i in itens} == {ESPACO_PDF, ESPACO_PIXEL}
    assert len(itens) == 3 and all(i.nivel_requerido == 3 for i in itens)
    assert db.get(Documento, doc_id).hash_censurado
    for rota in (f"/documentos/censurados/{doc_id}/arquivo", f"/documentos/{doc_id}/parcial"):
        resp = client.get(rota, headers=_auth(supervisor))
        assert resp.status_code == 200
        assert resp.headers["X-SafeMask-Integridade"] == "verificado"
        _verificar_tarjas(resp.content)
        assert client.get(rota, headers=_auth(seed["usuario_globex"])).status_code == 404
    assert client.get(f"/documentos/{doc_id}/original", headers=_auth(supervisor)).status_code == 403
    assert client.get(f"/documentos/{doc_id}/original", headers=auth).content == dados


@pytest.mark.usefixtures("tesseract_portugues")
def test_mesmo_valor_em_texto_e_imagem_tem_um_achado_duas_ocorrencias(tmp_path, db_session):
    # A troca preserva os comprimentos e os offsets PDF. A mesma expressão
    # aparece na camada pesquisável e em outra região inteiramente raster.
    origem = tmp_path / "misto-repetido.pdf"
    origem.write_bytes(AMOSTRA.read_bytes().replace(b"CRM 67890", b"CRM 12345"))
    scanner = _scanner()
    achados = scanner.detectar_achados(str(origem))
    assert len(achados) == 1
    assert achados[0]["valor"] == "CRM 12345"
    assert achados[0]["ocorrencias"] == 2
    resp = scanner.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                                 tmp_path / "originais", tmp_path / "censurados")
    assert resp["status"] == "CONCLUIDO"
    assert resp["total_sensiveis"] == 3  # Uma caixa textual + duas palavras raster.
    _verificar_tarjas(Path(resp["caminho_censurado"]).read_bytes(), ausentes=("CRM 12345",))


def test_hibrido_com_ocr_indisponivel_nao_publica_pdf(tmp_path, db_session, monkeypatch):
    origem = tmp_path / "misto.pdf"
    origem.write_bytes(AMOSTRA.read_bytes())

    def indisponivel(_):
        raise OcrIndisponivel("OCR indisponível")

    monkeypatch.setattr("scanner.scanner._ocr", indisponivel)
    scanner = _scanner()
    with pytest.raises(OcrIndisponivel):
        scanner.detectar_achados(str(origem))
    with pytest.raises(OcrIndisponivel):
        scanner.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                              tmp_path / "originais", tmp_path / "censurados")
    assert db_session.query(Documento).one().status_processamento == "ERRO"
    assert not list((tmp_path / "censurados").glob("*.pdf"))


def test_hibrido_com_caixa_ocr_invalida_nao_publica_pdf(tmp_path, db_session, monkeypatch):
    origem = tmp_path / "misto.pdf"
    origem.write_bytes(AMOSTRA.read_bytes())
    # O Tesseract reconheceu a expressão, mas entregou uma caixa sem área.
    monkeypatch.setattr("scanner.scanner._ocr", lambda _: ("CRM 12345", {
        "text": ["CRM", "12345"], "left": [104, 252], "top": [251, 251],
        "width": [102, 0], "height": [46, 46],
    }))
    scanner = _scanner()
    with pytest.raises(NenhumaMascaraAplicavel):
        scanner.detectar_achados(str(origem))
    with pytest.raises(NenhumaMascaraAplicavel):
        scanner.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                              tmp_path / "originais", tmp_path / "censurados")
    assert db_session.query(Documento).one().status_processamento == "ERRO"
    assert not list((tmp_path / "censurados").glob("*.pdf"))


@pytest.mark.usefixtures("tesseract_portugues")
def test_revisao_hibrida_desmarcar_texto_nao_remove_tarja_da_imagem(tmp_path, db_session):
    origem = tmp_path / "misto.pdf"
    origem.write_bytes(AMOSTRA.read_bytes())
    s = _scanner()
    achados = s.detectar_achados(str(origem))
    texto = next(a for a in achados if a["valor"] == "CRM 67890")
    resp = s.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                           tmp_path / "originais", tmp_path / "censurados",
                           ignorar={texto["id"]}, trechos_extras=["Codigo de teste ficticio:"])
    assert resp["ignorados"] == 1 and resp["trechos_nao_encontrados"] == 0
    assert resp["status"] == "CONCLUIDO"
    resultado = Path(resp["caminho_censurado"]).read_bytes()
    texto_final = _verificar_tarjas(resultado, CAIXAS[:2], ausentes=("CRM 12345", "Codigo de teste ficticio:"))
    assert "CRM 67890" in texto_final
    db_session.flush()
    assert db_session.query(DadoSensivel).filter_by(tipo_entidade="MANUAL").count() > 0


def test_hibrido_mantem_achado_textual_que_ocr_nao_reconheceu(tmp_path, db_session, monkeypatch):
    origem = tmp_path / "misto.pdf"
    origem.write_bytes(AMOSTRA.read_bytes())
    monkeypatch.setattr("scanner.scanner._ocr", lambda _: ("CRM 12345", {
        "text": ["CRM", "12345"], "left": [104, 252], "top": [251, 251],
        "width": [102, 168], "height": [46, 46],
    }))
    scanner = _scanner()
    assert {a["valor"] for a in scanner.detectar_achados(str(origem))} == {"CRM 67890", "CRM 12345"}
    resp = scanner.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                                 tmp_path / "originais", tmp_path / "censurados")
    assert resp["total_sensiveis"] == 3
    db_session.flush()
    itens = db_session.query(DadoSensivel).all()
    assert sorted(i.espaco_coordenadas for i in itens) == [ESPACO_PDF, ESPACO_PIXEL, ESPACO_PIXEL]


@pytest.mark.usefixtures("tesseract_portugues")
def test_ner_hibrido_cobre_entidade_que_so_existe_no_raster(tmp_path, db_session):
    origem = tmp_path / "misto.pdf"
    origem.write_bytes(AMOSTRA.read_bytes())
    scanner = _scanner()
    alvo = "Codigo de teste ficticio"

    def ner(texto):
        inicio = texto.find(alvo)
        return [] if inicio < 0 else [{"entity_group": "PESSOA", "start": inicio, "end": inicio + len(alvo)}]

    scanner.ia = ner
    resp = scanner.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                                 tmp_path / "originais", tmp_path / "censurados")
    assert resp["status"] == "CONCLUIDO"
    db_session.flush()
    itens = db_session.query(DadoSensivel).filter_by(tipo_entidade="PESSOA").all()
    assert len(itens) == 4 and all(i.espaco_coordenadas == ESPACO_PIXEL for i in itens)
    _verificar_tarjas(Path(resp["caminho_censurado"]).read_bytes(),
                      ausentes=("CRM 12345", "CRM 67890", "Codigo de teste ficticio"))


def test_revisao_hibrida_nao_confunde_ids_quando_ocr_encontra_novo_valor(tmp_path, monkeypatch):
    # Simula diferença de reconhecimento entre análise e upload. O ID
    # desmarcado não pode passar a identificar outro dado recém-detectado.
    origem = tmp_path / "misto.pdf"
    origem.write_bytes(AMOSTRA.read_bytes())
    def leitura(novo=False):
        valores = ["CRM", "12345"]
        xs = [104, 252]
        tops = [251, 251]
        if novo:
            valores = ["CRM", "34567"] + valores
            xs = [104, 252] + xs
            tops = [110, 110] + tops
        return (" ".join(valores), {"text": valores, "left": xs, "top": tops,
                                    "width": [102, 168] * (2 if novo else 1),
                                    "height": [46] * len(valores)})
    scanner = _scanner()
    monkeypatch.setattr("scanner.scanner._ocr", lambda _: leitura())
    antes = {a["valor"]: a["id"] for a in scanner.detectar_achados(str(origem))}
    monkeypatch.setattr("scanner.scanner._ocr", lambda _: leitura(True))
    depois = {a["valor"]: a["id"] for a in scanner.detectar_achados(str(origem))}
    assert depois["CRM 12345"] == antes["CRM 12345"]
    assert depois["CRM 34567"] not in antes.values()
    assert depois["CRM 67890"] == antes["CRM 67890"]
    # Um ID que corresponda a outro documento não é autorização para ignorar.
    outra = tmp_path / "outro.pdf"
    outra.write_bytes(origem.read_bytes() + b"\n% outra revisao")
    assert not set(depois.values()) & {a["id"] for a in scanner.detectar_achados(str(outra))}


def test_hibrido_ocr_vazio_falha_sem_saida(tmp_path, db_session, monkeypatch):
    origem = tmp_path / "misto.pdf"
    origem.write_bytes(AMOSTRA.read_bytes())
    monkeypatch.setattr("scanner.scanner._ocr", lambda _: ("", {"text": []}))
    scanner = _scanner()
    with pytest.raises(NenhumaMascaraAplicavel):
        scanner.detectar_achados(str(origem))
    with pytest.raises(NenhumaMascaraAplicavel):
        scanner.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                              tmp_path / "originais", tmp_path / "censurados")
    assert not list((tmp_path / "censurados").glob("*.pdf"))


@pytest.mark.usefixtures("tesseract_portugues")
def test_texto_curto_com_imagem_preserva_as_duas_fontes(tmp_path, db_session):
    origem = tmp_path / "misto-curto.pdf"
    dados = AMOSTRA.read_bytes()
    rotulo = b"Exemplo hibrido ficticio: "
    origem.write_bytes(dados.replace(rotulo, b" " * len(rotulo), 1))
    with pdfplumber.open(origem) as pdf:
        assert pdf.pages[0].extract_text().strip() == "CRM 67890"
        assert pdf.pages[0].images
    scanner = _scanner()
    achados = scanner.detectar_achados(str(origem))
    assert {a["valor"] for a in achados} == {"CRM 12345", "CRM 67890"}
    resp = scanner.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                                 tmp_path / "originais", tmp_path / "censurados")
    assert resp["status"] == "CONCLUIDO"
    _verificar_tarjas(Path(resp["caminho_censurado"]).read_bytes(), caixas=CAIXAS[:2])


@pytest.mark.usefixtures("tesseract_portugues")
def test_ner_hibrido_preserva_nivel_mais_restritivo_quando_fontes_discordam(tmp_path, db_session):
    origem = tmp_path / "misto.pdf"
    origem.write_bytes(AMOSTRA.read_bytes())
    scanner = _scanner()
    alvo = "Exemplo hibrido ficticio"

    def ner(texto):
        inicio = texto.find(alvo)
        if inicio < 0:
            return []
        # Mesmo nome no texto e no OCR, classificação depende das regiões
        # adicionais reconhecidas na imagem. As duas políticas devem valer.
        tipo = "PESSOA" if "Codigo de teste ficticio" in texto else "LOCAL"
        return [{"entity_group": tipo, "start": inicio, "end": inicio + len(alvo)}]

    scanner.ia = ner
    resp = scanner.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                                 tmp_path / "originais", tmp_path / "censurados")
    assert resp["status"] == "CONCLUIDO"
    db_session.flush()
    itens = db_session.query(DadoSensivel).all()
    entidades = {(i.tipo_entidade, i.nivel_requerido) for i in itens}
    assert ("LOCAL", 1) in entidades and ("PESSOA", 2) in entidades
    # A parcial de membro (nível 1) mantém coberto o nível mais restritivo.
    caixas = [(i.coordenadas, i.espaco_coordenadas, i.tipo_entidade)
              for i in itens if i.nivel_requerido > 1]
    parcial = scanner.gerar_pdf_parcial(str(origem), {0: caixas}, tmp_path, "parcial.pdf")
    _verificar_tarjas(parcial.read_bytes(), caixas=CAIXAS, ausentes=(alvo, "CRM 12345", "CRM 67890"))

@pytest.mark.usefixtures("tesseract_portugues")
@pytest.mark.parametrize(("valor", "mascara"), [
    ("CPF 529.982.247-25", "***.***.***-**"),
    ("Telefone (61) 99999-1234", None),
])
def test_mascara_hibrida_nao_reintroduz_caracteres(valor, mascara, tmp_path, db_session, monkeypatch):
    origem = tmp_path / "misto.pdf"
    texto = b"Exemplo hibrido ficticio: CRM 67890"
    assert texto in AMOSTRA.read_bytes()
    origem.write_bytes(AMOSTRA.read_bytes().replace(texto, valor.encode().ljust(len(texto))))
    scanner = _scanner()
    mascaras = []
    original = scanner._desenhar_caixa_pil

    def desenhar(*args, **kwargs):
        mascaras.append(kwargs.get("structured_mask"))
        return original(*args, **kwargs)

    monkeypatch.setattr(scanner, "_desenhar_caixa_pil", desenhar)
    resp = scanner.scan_and_save(str(origem), db_session, 1, "misto.pdf", 1,
                                 tmp_path / "originais", tmp_path / "censurados")
    assert resp["status"] == "CONCLUIDO"
    db_session.flush()
    assert db_session.query(DadoSensivel).filter_by(tipo_entidade="CPF" if mascara else "TELEFONE").count()
    if mascara:
        assert mascara in mascaras
    else:
        assert all(m is None for m in mascaras)
