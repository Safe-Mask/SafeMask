"""#284: cobertura de todos os achados, não apenas de uma caixa utilizável."""
import re

import pdfplumber
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.models.documentos import Documento
from scanner.coordenadas import ESPACO_PDF, ESPACO_PIXEL, normalizar
from scanner.scanner import DocumentScanner, NenhumaMascaraAplicavel, configuracoes_regex
from tests.conftest import gerar_pdf_texto


def _scanner():
    scanner = DocumentScanner.__new__(DocumentScanner)
    scanner.ia = None
    scanner.regex_config = configuracoes_regex()
    return scanner


def _scan(scanner, origem, db_session, tmp_path, **kwargs):
    return scanner.scan_and_save(
        str(origem), db_session, 1, "ficticio.pdf", 1,
        tmp_path / "originais", tmp_path / "censurados", **kwargs,
    )


def _sem_saida(db_session, tmp_path):
    assert not list((tmp_path / "censurados").glob("*.pdf"))
    doc = db_session.query(Documento).one()
    assert doc.status_processamento == "ERRO"
    assert not doc.caminho_storage


@pytest.mark.parametrize("coordenada", [float("nan"), float("inf"), -float("inf")])
def test_coordenada_nao_finita_recusada(coordenada):
    assert normalizar([coordenada, 20, 100, 60], ESPACO_PDF, 595, 842) is None


@pytest.mark.parametrize("caixas", [
    {0: [([20, 20, 80, 60], "pdf"), ([0, 0, 0, 0], "pdf")]},
    {0: [([20, 20, 80, 60], "pdf")], 1: [([20, 20, 80, 60], "pdf")]},
    {0: [([20, 20, 80, 60], "pdf"), (None, "pdf")]},
])
def test_parcial_recusa_qualquer_caixa_invalida(tmp_path, caixas):
    origem = tmp_path / "original.pdf"
    origem.write_bytes(gerar_pdf_texto(["CONTRATO FICTICIO DE TESTE"]))
    with pytest.raises(NenhumaMascaraAplicavel):
        _scanner().gerar_pdf_parcial(str(origem), caixas, tmp_path, "parcial.pdf")
    assert not (tmp_path / "parcial.pdf").exists()


@pytest.mark.parametrize("remover_todas", [True, False])
def test_achado_textual_sem_todas_as_ocorrencias_impede_saida(
    tmp_path, db_session, monkeypatch, remover_todas
):
    cpf = "123.456.789-09"
    origem = tmp_path / "original.pdf"
    origem.write_bytes(gerar_pdf_texto(["CONTRATO FICTICIO", f"CPF: {cpf}", f"CPF: {cpf}"]))
    busca = pdfplumber.page.Page.search

    def busca_incompleta(page, padrao, *args, **kwargs):
        resultado = busca(page, padrao, *args, **kwargs)
        if padrao == re.escape(cpf):
            return [] if remover_todas else resultado[:1]
        return resultado

    monkeypatch.setattr(pdfplumber.page.Page, "search", busca_incompleta)
    with pytest.raises(NenhumaMascaraAplicavel):
        _scan(_scanner(), origem, db_session, tmp_path)
    _sem_saida(db_session, tmp_path)


def _pdf_imagem(tmp_path, palavras):
    imagem = Image.new("RGB", (1000, 500), "white")
    d = ImageDraw.Draw(imagem)
    fonte = ImageFont.load_default(size=35)
    caixas = []
    x = 60
    for palavra in palavras:
        pos = (x, 100)
        d.text(pos, palavra, font=fonte, fill="black")
        caixa = d.textbbox(pos, palavra, font=fonte)
        caixas.append(caixa)
        x = caixa[2] + 15
    origem = tmp_path / "imagem.pdf"
    imagem.save(origem, format="PDF", resolution=150)
    dados = {
        "text": palavras,
        "left": [b[0] for b in caixas], "top": [b[1] for b in caixas],
        "width": [b[2] - b[0] for b in caixas], "height": [b[3] - b[1] for b in caixas],
    }
    return origem, dados, caixas


def test_ocr_ner_cobre_todas_palavras_inclusive_curta(tmp_path, db_session, monkeypatch):
    nome = "Pessoa de Teste"
    origem, dados, caixas = _pdf_imagem(tmp_path, nome.split())
    monkeypatch.setattr("scanner.scanner._ocr", lambda _: (nome, dados))
    scanner = _scanner()
    scanner.ia = lambda texto: [{"entity_group": "PESSOA", "start": 0, "end": len(nome)}]
    resultado = _scan(scanner, origem, db_session, tmp_path)
    assert resultado["status"] == "CONCLUIDO"
    assert resultado["total_sensiveis"] == len(caixas)
    with pdfplumber.open(resultado["caminho_censurado"]) as pdf:
        assert not pdf.pages[0].extract_text()
        raster = pdf.pages[0].to_image(resolution=72).original.convert("L")
        for caixa in caixas:
            regiao = raster.crop(caixa)
            escuros = sum(1 for n in regiao.getdata() if n < 100)
            assert escuros / (regiao.width * regiao.height) > .9


def test_ocr_sem_palavra_correspondente_impede_saida(tmp_path, db_session, monkeypatch):
    nome = "Pessoa de Teste"
    origem, dados, _ = _pdf_imagem(tmp_path, ["Pessoa", "outra", "Teste"])
    monkeypatch.setattr("scanner.scanner._ocr", lambda _: (nome, dados))
    scanner = _scanner()
    scanner.ia = lambda texto: [{"entity_group": "PESSOA", "start": 0, "end": len(nome)}]
    with pytest.raises(NenhumaMascaraAplicavel):
        _scan(scanner, origem, db_session, tmp_path)
    _sem_saida(db_session, tmp_path)


def test_ocr_texto_sem_caixas_concordantes_falha(monkeypatch):
    from scanner import scanner as modulo

    monkeypatch.setattr(modulo.pytesseract, "image_to_string", lambda *a, **kw: "Pessoa de Teste")
    monkeypatch.setattr(modulo.pytesseract, "image_to_data", lambda *a, **kw: {"text": ["Pessoa", "Teste"]})
    with pytest.raises(NenhumaMascaraAplicavel):
        modulo._ocr(Image.new("RGB", (100, 100), "white"))


def test_raster_ocr_usa_pixel_sem_offsets_do_pdf():
    class Raster:
        bbox = (100, 100, 200, 200)
        original = Image.new("RGB", (200, 200), "white")

        def _reproject(self, ponto):
            return (int((ponto[0] - 100) * 2), int((ponto[1] - 100) * 2))

    raster = Raster()
    _scanner()._desenhar_caixa_pil(raster, [20, 20, 80, 60], espaco=ESPACO_PIXEL)
    assert raster.original.getpixel((50, 50)) == (0, 0, 0)


def test_raster_caixa_invertida_nao_perde_borda():
    class Raster:
        original = Image.new("RGB", (200, 200), "white")

        def _reproject(self, ponto):
            return tuple(round(v) for v in ponto)

    raster = Raster()
    _scanner()._desenhar_caixa_pil(raster, [80, 60, 20, 20], espaco=ESPACO_PDF)
    assert raster.original.getpixel((20, 20)) == (0, 0, 0)
    assert raster.original.getpixel((80, 60)) == (0, 0, 0)
