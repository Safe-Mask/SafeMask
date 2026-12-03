"""#86/#234/#284: Gemini usa somente amostras fixas; HTTP sempre simulado."""
import base64
import hashlib
import json

import httpx
import pdfplumber
import pytest

from app.models.dado_sensivel import DadoSensivel
from app.models.documentos import Documento
from scanner import gemini_demo as demo
from scanner.scanner import DocumentScanner, NenhumaMascaraAplicavel, configuracoes_regex


@pytest.fixture(autouse=True)
def ambiente_ficticio(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("SAFEMASK_GEMINI_DEMO", "1")
    monkeypatch.setenv("SAFEMASK_GEMINI_CONFIRMAR_DADOS_FICTICIOS", "SIM")
    monkeypatch.setenv("SAFEMASK_GEMINI_MODELO", "gemini-modelo-ficticio")
    monkeypatch.setenv("GEMINI_API_KEY", "chave-ficticia-de-teste")

    def proibir(req):
        pytest.fail("Uma chamada HTTP inesperada foi tentada.")

    monkeypatch.setattr(demo, "_transporte", lambda: httpx.MockTransport(proibir))


def _resposta(achados=None):
    achados = [{"pagina": 1, "tipo": "PESSOA", "valor": demo.ALVO_DEMO}] if achados is None else achados
    return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(achados)}]}}]}


def _http(monkeypatch, resposta=None, status=200, raw=None, headers=None):
    chamadas = []

    def handler(req):
        chamadas.append(req)
        if raw is not None:
            return httpx.Response(status, content=raw, headers=headers)
        return httpx.Response(status, json=_resposta() if resposta is None else resposta, headers=headers)

    monkeypatch.setattr(demo, "_transporte", lambda: httpx.MockTransport(handler))
    return chamadas


def _hash(tipo="textual"):
    return hashlib.sha256(demo.pdf_demo(tipo)).hexdigest()


@pytest.mark.parametrize("tipo", ["textual", "digitalizado"])
def test_somente_bytes_da_amostra_autorizada_sao_enviados(monkeypatch, tipo):
    chamadas = _http(monkeypatch)
    assert demo.achados_para_hash("1" * 64) == []
    assert not chamadas
    assert demo.achados_para_hash(_hash(tipo)) == [("p0-GEMINI-PESSOA-1", "PESSOA", demo.ALVO_DEMO)]
    assert len(chamadas) == 1
    req = chamadas[0]
    assert req.method == "POST"
    assert str(req.url) == "https://generativelanguage.googleapis.com/v1beta/models/gemini-modelo-ficticio:generateContent"
    assert req.headers["x-goog-api-key"] == "chave-ficticia-de-teste"
    payload = json.loads(req.content)
    parts = payload["contents"][0]["parts"]
    blobs = [p["inlineData"] for p in parts if "inlineData" in p]
    assert len(blobs) == 1
    assert blobs[0]["mimeType"] == "application/pdf"
    assert base64.b64decode(blobs[0]["data"], validate=True) == demo.pdf_demo(tipo)
    assert demo.ALVO_DEMO not in "".join(p.get("text", "") for p in parts)
    assert "chave-ficticia" not in req.content.decode()
    assert payload["generationConfig"]["responseMimeType"] == "application/json"


def test_desligado_por_padrao(monkeypatch):
    chamadas = _http(monkeypatch)
    monkeypatch.delenv("SAFEMASK_GEMINI_DEMO")
    assert demo.achados_para_hash(_hash()) == []
    assert not chamadas


def test_pdf_com_nome_igual_e_bytes_diferentes_nao_e_enviado(monkeypatch, tmp_path):
    chamadas = _http(monkeypatch)
    caminho = tmp_path / "gemini-demo-textual.pdf"
    caminho.write_bytes(demo.pdf_demo("textual") + b"\n% diferente")
    assert demo.achados_para_arquivo(caminho) == []
    assert not chamadas


@pytest.mark.parametrize("variavel,valor", [
    ("ENVIRONMENT", "production"),
    ("ENVIRONMENT", ""),
    ("SAFEMASK_GEMINI_CONFIRMAR_DADOS_FICTICIOS", ""),
    ("SAFEMASK_GEMINI_MODELO", "../../outro"),
    ("SAFEMASK_GEMINI_MODELO", ""),
    ("GEMINI_API_KEY", ""),
])
def test_configuracao_insegura_bloqueia_amostra(monkeypatch, variavel, valor):
    chamadas = _http(monkeypatch)
    monkeypatch.setenv(variavel, valor)
    with pytest.raises(demo.GeminiDemoIndisponivel):
        demo.achados_para_hash(_hash())
    assert not chamadas


@pytest.mark.parametrize("status", [401, 404, 429, 302, 500])
def test_erros_http_bloqueiam_sem_expor_resposta_ou_chave(monkeypatch, status, caplog):
    chamadas = _http(monkeypatch, {"error": "chave-ficticia-de-teste"}, status=status)
    with pytest.raises(demo.GeminiDemoIndisponivel) as erro:
        demo.achados_para_hash(_hash())
    assert len(chamadas) == 1
    assert "chave-ficticia" not in str(erro.value) + caplog.text


@pytest.mark.parametrize("resposta", [
    _resposta([]),
    _resposta([{"pagina": 1, "tipo": "PESSOA", "valor": "alucinacao"}]),
    _resposta([{"pagina": 2, "tipo": "PESSOA", "valor": "Personagem Ficticio Azul Violeta"}]),
    _resposta([{"pagina": True, "tipo": "PESSOA", "valor": "Personagem Ficticio Azul Violeta"}]),
    _resposta([{"pagina": 1, "tipo": "PESSOA", "valor": "Personagem Ficticio Azul Violeta", "nivel": 1}]),
    _resposta([{"pagina": 1, "tipo": "CPF", "valor": "Personagem Ficticio Azul Violeta"}]),
    {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "[]"}]}}]},
    {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "nao JSON"}]}}]},
    {"candidates": []},
])
def test_resposta_invalida_ou_falso_negativo_bloqueia(monkeypatch, resposta):
    _http(monkeypatch, resposta)
    with pytest.raises(demo.GeminiDemoIndisponivel):
        demo.achados_para_hash(_hash())


@pytest.mark.parametrize("raw,headers", [
    (b"{" + b" " * 70000 + b"}", {}),
    (b'{"candidates":[],"candidates":[]}', {}),
    (b"{}", {"content-encoding": "gzip"}),
])
def test_entrada_invalida_excede_limites_ou_repete_chaves(monkeypatch, raw, headers):
    _http(monkeypatch, raw=raw, headers=headers)
    with pytest.raises(demo.GeminiDemoIndisponivel):
        demo.achados_para_hash(_hash())


def test_timeout_bloqueia_sem_expor_excecao_da_rede(monkeypatch):
    def handler(req):
        raise httpx.ReadTimeout("segredo do transporte", request=req)
    monkeypatch.setattr(demo, "_transporte", lambda: httpx.MockTransport(handler))
    with pytest.raises(demo.GeminiDemoIndisponivel) as erro:
        demo.achados_para_hash(_hash())
    assert "segredo" not in str(erro.value)


def _scanner():
    s = DocumentScanner.__new__(DocumentScanner)
    s.ia = None
    s.regex_config = configuracoes_regex()
    return s


# Caixas das quatro palavras na amostra digitalizada criada exclusivamente
# para este teste; em produção o OCR real precisa reconhecer o valor exato.
_CAIXAS_OCR = [(100, 220, 398, 265), (418, 219, 583, 256),
                (603, 219, 705, 256), (725, 219, 891, 256)]


def _ocr_amostra(_):
    return demo.ALVO_DEMO, {
        "text": demo.ALVO_DEMO.split(),
        "left": [b[0] for b in _CAIXAS_OCR], "top": [b[1] for b in _CAIXAS_OCR],
        "width": [b[2] - b[0] for b in _CAIXAS_OCR],
        "height": [b[3] - b[1] for b in _CAIXAS_OCR],
    }


@pytest.mark.parametrize("tipo", ["textual", "digitalizado"])
def test_achado_gemini_mapeado_tarjado_e_preservado_na_parcial(
    monkeypatch, tmp_path, db_session, tipo
):
    chamadas = _http(monkeypatch)
    origem = tmp_path / "demo.pdf"
    origem.write_bytes(demo.pdf_demo(tipo))
    if tipo == "digitalizado":
        monkeypatch.setattr("scanner.scanner._ocr", _ocr_amostra)
        caixas = _CAIXAS_OCR
    else:
        with pdfplumber.open(origem) as pdf:
            ret = pdf.pages[0].search(demo.ALVO_DEMO)[0]
            caixas = [tuple(round(ret[k] * 150 / 72) for k in ("x0", "top", "x1", "bottom"))]

    s = _scanner()
    achados = s.detectar_achados(str(origem))
    assert [(a["tipo"], a["valor"]) for a in achados] == [("PESSOA", demo.ALVO_DEMO)]
    resultado = s.scan_and_save(
        str(origem), db_session, 1, "amostra.pdf", 1,
        tmp_path / "originais", tmp_path / "censurados",
        ignorar={achados[0]["id"]},  # alvo da amostra nao pode ser desmarcado
    )
    db_session.flush()
    itens = db_session.query(DadoSensivel).filter_by(doc_id=resultado["doc_id"]).all()
    assert len(itens) == len(caixas)
    assert {(x.tipo_entidade, x.nivel_requerido) for x in itens} == {("PESSOA", 2)}
    assert resultado["status"] == "CONCLUIDO"
    assert len(chamadas) == 2
    parcial = s.gerar_pdf_parcial(
        str(origem), {0: [(x.coordenadas, x.espaco_coordenadas, x.tipo_entidade) for x in itens]},
        tmp_path, "parcial.pdf",
    )
    assert len(chamadas) == 2  # parcial usa apenas coordenadas salvas
    for arquivo in (resultado["caminho_censurado"], parcial):
        with pdfplumber.open(arquivo) as pdf:
            assert not pdf.pages[0].extract_text().strip()
            assert not pdf.pages[0].chars
            raster = pdf.pages[0].to_image(resolution=72).original.convert("L")
            for caixa in caixas:
                h = raster.crop(caixa).histogram()
                assert sum(h[:100]) / sum(h) > .95


def test_ocr_sem_valor_exato_bloqueia_pdf_demo(monkeypatch, tmp_path, db_session):
    _http(monkeypatch)
    origem = tmp_path / "imagem.pdf"
    origem.write_bytes(demo.pdf_demo("digitalizado"))
    monkeypatch.setattr("scanner.scanner._ocr", lambda _: ("Nome diferente", {"text": ["Nome", "diferente"]}))
    with pytest.raises(NenhumaMascaraAplicavel):
        _scanner().scan_and_save(
            str(origem), db_session, 1, "amostra.pdf", 1,
            tmp_path / "originais", tmp_path / "censurados",
        )
    assert not list((tmp_path / "censurados").glob("*.pdf"))
    assert db_session.query(Documento).one().status_processamento == "ERRO"


def test_provedor_indisponivel_nao_gera_pdf_demo(monkeypatch, tmp_path, db_session):
    _http(monkeypatch, status=404)
    origem = tmp_path / "amostra.pdf"
    origem.write_bytes(demo.pdf_demo("textual"))
    with pytest.raises(demo.GeminiDemoIndisponivel):
        _scanner().scan_and_save(
            str(origem), db_session, 1, "amostra.pdf", 1,
            tmp_path / "originais", tmp_path / "censurados",
        )
    assert not list((tmp_path / "censurados").glob("*.pdf"))
    assert db_session.query(Documento).one().status_processamento == "ERRO"


def test_smoke_exige_modo_explicito_e_apenas_tipo_fixo(monkeypatch):
    chamadas = _http(monkeypatch)
    assert demo.smoke("textual") == 1
    assert len(chamadas) == 1
    monkeypatch.delenv("SAFEMASK_GEMINI_DEMO")
    with pytest.raises(demo.GeminiDemoIndisponivel):
        demo.smoke("textual")
    assert len(chamadas) == 1


@pytest.mark.parametrize("status", [404, 429])
def test_api_informa_indisponibilidade_gemini_sem_salvar(client, seed, monkeypatch, status):
    from app.core.security import criar_token_jwt
    from app.routes import documentos

    monkeypatch.setattr(documentos, "get_scanner", _scanner)
    chamadas = _http(monkeypatch, {"error": "chave-ficticia-de-teste"}, status=status)
    auth = {"Authorization": f"Bearer {criar_token_jwt({'sub': 'ana@safemask.example.com', 'nome': 'Ana'})}"}
    arquivos = {"file": ("demonstracao.pdf", demo.pdf_demo(), "application/pdf")}
    antes = seed["db"].query(Documento).count()
    analise = client.post("/documentos/analisar", headers=auth, files=arquivos)
    upload = client.post(
        "/documentos/upload", headers=auth, files=arquivos,
        data={"titulo": "Demo ficticia", "nivel_seguranca": "1", "teams": f"[{seed['equipe_a'].team_id}]"},
    )
    assert analise.status_code == upload.status_code == 503
    assert all("Gemini" in r.json()["detail"] and "chave-ficticia" not in r.text for r in (analise, upload))
    assert len(chamadas) == 2
    assert seed["db"].query(Documento).filter(Documento.status_processamento != "ERRO").count() == antes


@pytest.fixture
def tesseract_portugues():
    """OCR real obrigatório quando solicitado, senão skip explícito."""
    import os

    import pytesseract

    try:
        disp = "por" in pytesseract.get_languages()
    except pytesseract.TesseractNotFoundError:
        disp = False
    if not disp:
        motivo = "Tesseract real com idioma por não disponível neste ambiente."
        if os.getenv("SAFEMASK_TESTE_OCR_REAL") == "1":
            pytest.fail(motivo)
        pytest.skip(motivo)


def _verificar_pdf_raster_ocr(conteudo, caixas_protegidas, nome_visivel, rotulo_visivel):
    """Avalia camada, raster e OCR independente da saída, em boxes conhecidos."""
    import io

    import pytesseract

    with pdfplumber.open(io.BytesIO(conteudo)) as pdf:
        assert len(pdf.pages) == 1
        pagina = pdf.pages[0]
        assert not pagina.extract_text().strip()
        assert not pagina.chars
        imagem = pagina.to_image(resolution=150).original.convert("L")
        # A versão rasterizada pode ter MediaBox diferente do original.
        # Normaliza à grade da amostra para verificar as áreas conhecidas;
        # não depende das coordenadas fornecidas pelo scanner.
        for x0, y0, x1, y1 in caixas_protegidas:
            caixa = (
                round(x0 * imagem.width / 1500),
                round(y0 * imagem.height / 750),
                round(x1 * imagem.width / 1500),
                round(y1 * imagem.height / 750),
            )
            h = imagem.crop(caixa).histogram()
            assert sum(h[:100]) / sum(h) > 0.95
        reconhecido = " ".join(pytesseract.image_to_string(imagem, lang="por").split())
        if nome_visivel:
            assert demo.ALVO_DEMO in reconhecido
        else:
            for palavra in demo.ALVO_DEMO.split():
                assert palavra.casefold() not in reconhecido.casefold()
        if rotulo_visivel:
            assert "Nome ficticio para demonstracao:" in reconhecido
        else:
            assert "demonstracao" not in reconhecido.casefold()


@pytest.mark.usefixtures("tesseract_portugues")
def test_gemini_ocr_portugues_real_matriz_e_integridade(client, seed, monkeypatch):
    """#284: só HTTP Gemini simulado; OCR real, revisão, upload e downloads reais."""
    from app.core.security import criar_token_jwt
    from app.models.usuario import Usuario
    from app.models.usuario_equipe import UsuarioEquipe
    from app.routes import documentos
    from scanner.coordenadas import ESPACO_PIXEL

    # Exercita explicitamente a matriz padrão; aprovação é uma condição
    # adicional coberta por sua própria suíte.
    monkeypatch.delenv("SAFEMASK_EXIGIR_APROVACAO_DESMASCARAMENTO", raising=False)
    monkeypatch.delenv("SAFEMASK_NIVEL_MIN_DESCENSURA", raising=False)
    monkeypatch.setenv("SAFEMASK_INTEGRIDADE_ESTRITA", "true")
    scanner = _scanner()
    monkeypatch.setattr(documentos, "get_scanner", lambda: scanner)
    chamadas = _http(monkeypatch)

    def auth(usuario):
        return {"Authorization": f"Bearer {criar_token_jwt({'sub': usuario.email})}"}

    def criar_pessoa(nome, cargo, equipe):
        db = seed["db"]
        pessoa = Usuario(
            nome=nome, email=f"{nome}@ocr.example.com", senha_hash="hash-ficticio",
            organizacao_id=seed["organizacao"].organizacao_id,
        )
        db.add(pessoa)
        db.flush()
        db.add(UsuarioEquipe(user_id=pessoa.user_id, team_id=equipe.team_id, cargo_id=cargo.cargo_id))
        db.commit()
        return pessoa

    membro = criar_pessoa("membro", seed["cargo_membro"], seed["equipe_a"])
    supervisor = criar_pessoa("supervisor", seed["cargo_supervisor"], seed["equipe_a"])
    outro = criar_pessoa("outra-equipe", seed["cargo_lider"], seed["equipe_b"])
    lider = seed["usuario"]
    dados = demo.pdf_demo("digitalizado")
    arquivo = {"file": ("amostra.pdf", dados, "application/pdf")}
    analise = client.post("/documentos/analisar", headers=auth(lider), files=arquivo)
    assert analise.status_code == 200, analise.text
    achados = analise.json()["achados"]
    assert len(achados) == 1 and achados[0]["tipo"] == "PESSOA"
    assert achados[0]["obrigatorio"] is True
    assert demo.ALVO_DEMO not in analise.text
    resposta = client.post(
        "/documentos/upload",
        headers=auth(lider),
        files=arquivo,
        data={
            "titulo": "OCR ficticio",
            "nivel_seguranca": "1",
            "teams": json.dumps([seed["equipe_a"].team_id]),
            "ignorar": json.dumps([achados[0]["id"]]),
            "trechos_extras": json.dumps(["Nome ficticio para demonstracao:"]),
        },
    )
    assert resposta.status_code == 201, resposta.text
    doc_id = resposta.json()["doc_id"]
    assert len(chamadas) == 2

    db = seed["db"]
    itens = db.query(DadoSensivel).filter_by(doc_id=doc_id).all()
    # Quatro palavras do nome e quatro do rótulo manual.
    assert len(itens) == 8
    assert all(i.espaco_coordenadas == ESPACO_PIXEL and i.pagina == 0 for i in itens)
    assert sorted((i.tipo_entidade, i.nivel_requerido) for i in itens) == (
        [("MANUAL", 3)] * 4 + [("PESSOA", 2)] * 4
    )
    assert db.get(Documento, doc_id).hash_censurado

    caixas_rotulo = [(105, 100, 239, 136), (258, 99, 412, 136),
                     (434, 108, 535, 145), (557, 99, 910, 136)]
    caixas_completas = _CAIXAS_OCR + caixas_rotulo
    rota_censurado = f"/documentos/censurados/{doc_id}/arquivo"
    rota_parcial = f"/documentos/{doc_id}/parcial"
    rota_original = f"/documentos/{doc_id}/original"
    for pessoa in (membro, supervisor, lider):
        censurado = client.get(rota_censurado, headers=auth(pessoa))
        assert censurado.status_code == 200
        assert censurado.headers["X-SafeMask-Integridade"] == "verificado"
        _verificar_pdf_raster_ocr(censurado.content, caixas_completas, False, False)

    parcial_membro = client.get(rota_parcial, headers=auth(membro))
    assert parcial_membro.status_code == 200
    _verificar_pdf_raster_ocr(parcial_membro.content, caixas_completas, False, False)
    parcial_supervisor = client.get(rota_parcial, headers=auth(supervisor))
    assert parcial_supervisor.status_code == 200
    _verificar_pdf_raster_ocr(parcial_supervisor.content, caixas_rotulo, True, False)

    assert client.get(rota_original, headers=auth(membro)).status_code == 403
    assert client.get(rota_original, headers=auth(supervisor)).status_code == 403
    for rota in (rota_parcial, rota_original):
        integral = client.get(rota, headers=auth(lider))
        assert integral.status_code == 200
        assert integral.content == dados
        _verificar_pdf_raster_ocr(integral.content, [], True, True)
    for pessoa in (outro, seed["usuario_globex"]):
        for rota in (rota_censurado, rota_parcial, rota_original):
            assert client.get(rota, headers=auth(pessoa)).status_code == 404
    # Nenhum download reenvia o PDF ao provedor.
    assert len(chamadas) == 2


def test_amostra_versionada_adulterada_mesmo_tamanho_bloqueia(monkeypatch, tmp_path):
    """O hash do upload não substitui a confirmação dos bytes a transmitir."""
    chamadas = _http(monkeypatch)
    original = demo.pdf_demo("digitalizado")
    digest = hashlib.sha256(original).hexdigest()
    pasta = tmp_path / "fixtures"
    pasta.mkdir()
    alterada = bytearray(original)
    alterada[-2] ^= 1
    assert len(alterada) == len(original)
    (pasta / "gemini-demo-digitalizado.pdf").write_bytes(alterada)
    monkeypatch.setattr(demo, "__file__", str(tmp_path / "gemini_demo.py"))
    with pytest.raises(demo.GeminiDemoIndisponivel):
        demo.achados_para_hash(digest)
    assert not chamadas


def test_pdf_malformado_com_nome_da_amostra_bloqueia_antes_do_provedor(client, seed, monkeypatch):
    from app.core.security import criar_token_jwt

    chamadas = _http(monkeypatch)
    auth = {"Authorization": f"Bearer {criar_token_jwt({'sub': seed['usuario'].email})}"}
    arquivos = {"file": ("gemini-demo-digitalizado.pdf", b"%PDF-1.4\ntruncado", "application/pdf")}
    antes = seed["db"].query(Documento).count()
    analise = client.post("/documentos/analisar", headers=auth, files=arquivos)
    upload = client.post(
        "/documentos/upload", headers=auth, files=arquivos,
        data={"titulo": "Ficticio", "nivel_seguranca": "1", "teams": json.dumps([seed["equipe_a"].team_id])},
    )
    assert analise.status_code == upload.status_code == 400
    assert not chamadas
    assert seed["db"].query(Documento).count() == antes


@pytest.mark.usefixtures("tesseract_portugues")
def test_pdf_hibrido_nao_pode_entregar_dado_visivel_sem_tarja(monkeypatch, tmp_path, db_session):
    """O documento híbrido deve concluir com ambas as regiões realmente cobertas."""
    import io
    from pathlib import Path

    import pytesseract

    from scanner.scanner import _ocr

    chamadas = _http(monkeypatch)
    dados = (Path(demo.__file__).parent / "fixtures" / "hibrido-regressao.pdf").read_bytes()
    origem = tmp_path / "hibrido.pdf"
    origem.write_bytes(dados)
    with pdfplumber.open(origem) as pdf:
        pagina = pdf.pages[0]
        texto = pagina.extract_text()
        assert len(texto) >= 20
        assert "CRM 67890" in texto and "CRM 12345" not in texto
        assert pagina.images
        texto_ocr, _ = _ocr(pagina.to_image(resolution=150).original)
        # Se OCR ou amostra falharem, não classificar como a lacuna conhecida.
        assert "CRM 12345" in texto_ocr and "CRM 67890" in texto_ocr

    s = _scanner()
    resultado = s.scan_and_save(
        str(origem), db_session, 1, "hibrido.pdf", 1,
        tmp_path / "originais", tmp_path / "censurados",
    )
    assert resultado["status"] == "CONCLUIDO"
    assert not chamadas  # híbrido não é amostra autorizada Gemini.
    saida = Path(resultado["caminho_censurado"]).read_bytes()
    with pdfplumber.open(io.BytesIO(saida)) as pdf:
        pagina = pdf.pages[0]
        assert not pagina.extract_text().strip()
        imagem = pagina.to_image(resolution=150).original.convert("L")
        texto_final = pytesseract.image_to_string(imagem, lang="por")
    assert "CRM 67890" not in texto_final
    assert "CRM 12345" not in texto_final
    # Não basta o OCR deixar de reconhecer; confirmar também a opacidade.
    for x0, y0, x1, y1 in ((104, 251, 206, 297), (252, 251, 420, 297),
                           (460, 27, 532, 53), (545, 29, 636, 53)):
        hist = imagem.crop((
            round(x0 * imagem.width / 1500), round(y0 * imagem.height / 750),
            round(x1 * imagem.width / 1500), round(y1 * imagem.height / 750),
        )).histogram()
        assert sum(hist[:100]) / sum(hist) > 0.95


def test_prazo_total_cancela_resposta_lenta_em_blocos(monkeypatch):
    import asyncio
    import time

    dados = json.dumps(_resposta()).encode()

    class RespostaLenta(httpx.SyncByteStream, httpx.AsyncByteStream):
        def __iter__(self):
            for inicio in range(0, len(dados), 30):
                time.sleep(.04)
                yield dados[inicio:inicio + 30]

        async def __aiter__(self):
            for inicio in range(0, len(dados), 30):
                await asyncio.sleep(.04)
                yield dados[inicio:inicio + 30]

    monkeypatch.setattr(demo, "_LIMITE_TOTAL_SEGUNDOS", .06, raising=False)
    monkeypatch.setattr(demo, "_transporte", lambda: httpx.MockTransport(
        lambda _: httpx.Response(200, stream=RespostaLenta())))
    with pytest.raises(demo.GeminiDemoIndisponivel):
        demo.achados_para_hash(_hash())
    # A vaga é liberada após timeout e permite uma tentativa válida.
    chamadas = _http(monkeypatch)
    assert len(demo.achados_para_hash(_hash())) == 1 and len(chamadas) == 1
