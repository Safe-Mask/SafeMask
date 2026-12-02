"""#128: RF-019 exige máscara fixa **@** sem qualquer parte do email."""
import io

import pdfplumber
import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont

from scanner.scanner import DocumentScanner, configuracoes_regex
from tests.conftest import gerar_pdf_texto


def _scanner():
    s = DocumentScanner.__new__(DocumentScanner)
    s.ia = None
    s.regex_config = configuracoes_regex()
    return s


@pytest.mark.parametrize("value", ["a@b.co", "titular+tag@example.invalid", "nome.sobrenome@sub.example.invalid"])
def test_mascara_email_fixa(value):
    from scanner.patterns import mask_email

    assert mask_email(value) == "**@**"
    assert mask_email("nao email") is None


def _fracao_escura(imagem, caixa):
    hist = imagem.convert("L").crop(caixa).histogram()
    return sum(hist[:100]) / sum(hist)


@pytest.mark.parametrize("digitalizado", [False, True])
def test_pdf_aplica_mascara_email_sem_dado_recuperavel(
    tmp_path, db_session, monkeypatch, digitalizado
):
    email = "titular@example.invalid"
    origem = tmp_path / "origem.pdf"
    if digitalizado:
        imagem = Image.new("RGB", (1200, 600), "white")
        d = ImageDraw.Draw(imagem)
        fonte = ImageFont.load_default(size=40)
        coord = d.textbbox((90, 110), email, font=fonte)
        d.text((90, 110), email, font=fonte, fill="black")
        imagem.save(origem, format="PDF", resolution=150)
        x0, y0, x1, y1 = coord
        dados = {"text": [email], "left": [x0], "top": [y0], "width": [x1-x0], "height": [y1-y0]}
        monkeypatch.setattr("scanner.scanner._ocr", lambda _: (email, dados))
    else:
        origem.write_bytes(gerar_pdf_texto(["Documento ficticio para testar mascara", email]))
        with pdfplumber.open(origem) as pdf:
            achado = pdf.pages[0].search(email)[0]
            coord = tuple(round(achado[k] * 150 / 72) for k in ("x0", "top", "x1", "bottom"))

    resultado = _scanner().scan_and_save(
        str(origem), db_session, 1, "fixture.pdf", 1,
        tmp_path / "originais", tmp_path / "censurados",
    )
    assert resultado["status"] == "CONCLUIDO"
    with open(resultado["caminho_censurado"], "rb") as arquivo:
        bruto = arquivo.read()
    assert email.encode() not in bruto
    with pdfplumber.open(io.BytesIO(bruto)) as pdf:
        assert not pdf.pages[0].extract_text().strip()
        assert not pdf.pages[0].chars
        raster = pdf.pages[0].to_image(resolution=72).original
        # Região escurecida, mas com o marcador branco. Tarja sólida não atende
        # RF-019; texto original sobre fundo branco também não atende.
        proporcao = _fracao_escura(raster, coord)
        assert 0.75 < proporcao < 0.99


def test_mascara_email_caixa_pequena_fica_preta_sem_vazamento():
    from scanner.redaction import draw_email_mask

    imagem = Image.new("RGB", (20, 20), "white")
    draw_email_mask(imagem, (10, 10, 11, 11))
    assert imagem.crop((10, 10, 12, 12)).getextrema() == ((0, 0), (0, 0), (0, 0))
    assert imagem.getpixel((9, 10)) == (255, 255, 255)
    assert imagem.getpixel((12, 10)) == (255, 255, 255)


def test_parcial_protege_email_com_mascara_fixa(tmp_path):
    email = "titular@example.invalid"
    origem = tmp_path / "original.pdf"
    origem.write_bytes(gerar_pdf_texto(["Documento ficticio para testar mascara", email]))
    with pdfplumber.open(origem) as pdf:
        achado = pdf.pages[0].search(email)[0]
    pontos = [achado[k] for k in ("x0", "top", "x1", "bottom")]
    coords = tuple(round(n * 150 / 72) for n in pontos)
    saida = _scanner().gerar_pdf_parcial(str(origem), {0: [(pontos, "pdf", "EMAIL")]}, tmp_path, "parcial.pdf")
    with pdfplumber.open(saida) as pdf:
        assert not pdf.pages[0].extract_text().strip()
        raster = pdf.pages[0].to_image(resolution=72).original
        assert 0.75 < _fracao_escura(raster, coords) < 0.99


def _raster_pdf(caminho):
    with pdfplumber.open(caminho) as pdf:
        assert not pdf.pages[0].extract_text().strip()
        return pdf.pages[0].to_image(resolution=72).original.convert("RGB")


@pytest.mark.parametrize("digitalizado", [False, True])
def test_email_sobreposto_telefone_nao_reintroduz_digitos(
    tmp_path, db_session, monkeypatch, digitalizado
):
    """Os pixels protegidos devem ser iguais à máscara de e-mail isolada.

    O telefone é um achado válido dentro do e-mail, mas seu marcador retém
    dígitos reais. No OCR, ambos podem até compartilhar a mesma caixa.
    """
    from app.models.dado_sensivel import DadoSensivel

    email = "1198765-4321@example.invalid"
    origem = tmp_path / "origem.pdf"
    if digitalizado:
        imagem = Image.new("RGB", (1400, 700), "white")
        desenho = ImageDraw.Draw(imagem)
        fonte = ImageFont.load_default(size=42)
        x0, y0, x1, y1 = desenho.textbbox((90, 110), email, font=fonte)
        desenho.text((90, 110), email, font=fonte, fill="black")
        imagem.save(origem, format="PDF", resolution=150)
        dados = {"text": [email], "left": [x0], "top": [y0], "width": [x1-x0], "height": [y1-y0]}
        coord = (x0, y0, x1, y1)
        monkeypatch.setattr("scanner.scanner._ocr", lambda _: (email, dados))
    else:
        origem.write_bytes(gerar_pdf_texto(["Documento ficticio para testar sobreposicao", email]))
        with pdfplumber.open(origem) as pdf:
            achado = pdf.pages[0].search(email)[0]
            coord = tuple(round(achado[k] * 150 / 72) for k in ("x0", "top", "x1", "bottom"))


    def scan(s, nome):
        return s.scan_and_save(
            str(origem), db_session, 1, nome, 1,
            tmp_path / "originais", tmp_path / nome,
        )

    scanner_referencia = _scanner()
    scanner_referencia.regex_config = {"EMAIL": scanner_referencia.regex_config["EMAIL"]}
    esperado = scan(scanner_referencia, "referencia")
    real = scan(_scanner(), "sobreposto")
    db_session.flush()
    assert real["status"] == "CONCLUIDO"
    # Não remover o achado secundário: sua política poderá ter outro nível.
    tipos = {(i.tipo_entidade, i.nivel_requerido) for i in
             db_session.query(DadoSensivel).filter_by(doc_id=real["doc_id"])}
    assert tipos == {("EMAIL", 2), ("TELEFONE", 2)}
    raster = _raster_pdf(real["caminho_censurado"])
    referencia = _raster_pdf(esperado["caminho_censurado"])
    assert raster.size == referencia.size
    # OCR pode adicionar um pixel de margem opaca (arredondamento da caixa),
    # alterando valores JPEG nos limites. A area original do email deve ter
    # somente a mesma mascara, sem glifos extras numa escala 0..255.
    diferenca = ImageChops.difference(raster.crop(coord), referencia.crop(coord))
    assert max(ext[1] for ext in diferenca.getextrema()) <= 10


def test_mascara_telefone_nao_revela_trecho_manual_sobreposto(
    tmp_path, db_session
):
    # Mesmo em sobreposição parcial, uma máscara que reutiliza dígitos pode
    # reposicioná-los fora da caixa do outro achado; prefira a tarja opaca.
    telefone = "1198765-4321"
    origem = tmp_path / "origem.pdf"
    origem.write_bytes(gerar_pdf_texto(["Documento ficticio para testar sobreposicao", telefone]))
    with pdfplumber.open(origem) as pdf:
        caixa = pdf.pages[0].search(telefone)[0]
        coord = tuple(round(caixa[k] * 150 / 72) for k in ("x0", "top", "x1", "bottom"))
    resultado = _scanner().scan_and_save(
        str(origem), db_session, 1, "sobreposto.pdf", 1,
        tmp_path / "originais", tmp_path / "censurados",
        trechos_extras=["4321"],
    )
    raster = _raster_pdf(resultado["caminho_censurado"])
    assert _fracao_escura(raster, coord) > .995


def test_telefone_sem_sobreposicao_mantem_mascara_estruturada(tmp_path, db_session):
    telefone = "61 99876-5432"
    origem = tmp_path / "origem.pdf"
    origem.write_bytes(gerar_pdf_texto([
        "Documento ficticio para testar sobreposicao",
        "1198765-4321@example.invalid",
        telefone,
    ]))
    with pdfplumber.open(origem) as pdf:
        caixa = pdf.pages[0].search(telefone)[0]
        coord = tuple(round(caixa[k] * 150 / 72) for k in ("x0", "top", "x1", "bottom"))
    resultado = _scanner().scan_and_save(
        str(origem), db_session, 1, "sobreposto.pdf", 1,
        tmp_path / "originais", tmp_path / "censurados",
    )
    raster = _raster_pdf(resultado["caminho_censurado"])
    assert 0.65 < _fracao_escura(raster, coord) < 0.99


@pytest.mark.parametrize("email_primeiro", [True, False])
def test_parcial_sobreposta_preserva_mascara_email_independente_da_ordem(tmp_path, email_primeiro):
    telefone = "1198765-4321"
    email = f"{telefone}@example.invalid"
    origem = tmp_path / "origem.pdf"
    origem.write_bytes(gerar_pdf_texto(["Documento ficticio para testar sobreposicao", email]))
    with pdfplumber.open(origem) as pdf:
        caixas = [pdf.pages[0].search(v)[0] for v in (email, telefone)]
    itens = [([c[k] for k in ("x0", "top", "x1", "bottom")], "pdf", tipo)
             for c, tipo in zip(caixas, ("EMAIL", "TELEFONE"), strict=True)]
    s = _scanner()
    ref = s.gerar_pdf_parcial(str(origem), {0: itens[:1]}, tmp_path, "referencia.pdf")
    if not email_primeiro:
        itens.reverse()
    real = s.gerar_pdf_parcial(str(origem), {0: itens}, tmp_path, "sobreposta.pdf")
    assert _raster_pdf(ref).tobytes() == _raster_pdf(real).tobytes()
