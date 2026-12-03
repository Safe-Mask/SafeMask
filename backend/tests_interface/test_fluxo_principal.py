"""Fluxo principal no navegador (PI-III #16).

Login, Novo Upload com a revisão das tarjas, Documentos Censurados
(detalhes e "Fechar detalhes") e página da equipe, numa API e num banco
descartáveis. Pegaria os bugs do PI-III #187 (Equipe "-" nos detalhes), #193
("Fechar detalhes" não fechava) e #194 (cartão cortado com nome longo), e o
formulário de membros que aparecia para quem não é líder.

Executar: ver tests_interface/conftest.py.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.conftest import gerar_pdf_texto  # noqa: E402
from tests_interface.servidores import CONTAS, EQUIPE, SENHA  # noqa: E402

NOME_LONGO = "2020_09_23_09_08_06_5dou_publicacao3oaditivo_censurado"


def _entrar(page, ambiente, cargo):
    page.goto(f"{ambiente.telas_url}/frontend/html/auth/login.html")
    page.fill("input[type=email]", CONTAS[cargo][1])
    page.fill("input[type=password]", SENHA)
    page.press("input[type=password]", "Enter")
    page.wait_for_url("**/dashboard.html")


def _enviar_documento(page, ambiente, titulo, desmarcar=None):
    pdf = gerar_pdf_texto(["Contrato de teste", "CPF 529.982.247-25", "E-mail titular@exemplo.com.br",
                           "CNPJ 11.222.333/0001-81"])
    page.goto(f"{ambiente.telas_url}/frontend/html/documentos/censurar.html")
    page.set_input_files("#documentInput", {"name": "contrato.pdf", "mimeType": "application/pdf", "buffer": pdf})
    page.click("#censorStartBtn")
    page.wait_for_selector(".finding-item")
    assert page.locator(".finding-item").count() == 3
    # O valor aparece mascarado na revisão (#208).
    assert "529.982" not in page.inner_text("#findingsList")
    if desmarcar:
        page.locator(".finding-item", has_text=desmarcar).locator("input").uncheck()
        assert page.inner_text("#findingsCount") == "2 de 3 marcados"
    page.locator("#teamPicker label", has_text=EQUIPE).click()
    page.fill("#docTitleInput", titulo)
    page.click("#saveCensoredDocBtn")
    page.wait_for_url("**/censurados.html?doc_id=*")
    return int(page.url.split("doc_id=")[1])


def test_fluxo_do_lider(pagina, ambiente):
    page = pagina
    _entrar(page, ambiente, "lider")
    _enviar_documento(page, ambiente, NOME_LONGO, desmarcar="CNPJ")

    # Detalhes abertos, com a equipe preenchida (#187).
    page.wait_for_selector("#detailShell", state="visible")
    assert page.inner_text("#detailTeam") == EQUIPE
    assert page.is_hidden("#detailEmptyState")

    # Cartão com nome longo não sai do painel (#194).
    painel = page.locator(".docs-list-panel").bounding_box()
    cartao = page.locator(".doc-card").first.bounding_box()
    assert cartao["x"] + cartao["width"] <= painel["x"] + painel["width"] + 1

    # "Fechar detalhes" esconde os detalhes e mostra o vazio (#193).
    page.click("#closeDetailsBtn")
    assert page.is_hidden("#detailShell")
    assert page.is_visible("#detailEmptyState")

    # Página da equipe: o líder vê o formulário de membros e o documento.
    page.goto(f"{ambiente.telas_url}/frontend/html/equipes/detalhe.html?team_id={ambiente.team_id}")
    page.wait_for_selector("#memberAddForm", state="visible")
    assert NOME_LONGO in page.content()


def test_membro_nao_ve_o_formulario_de_membros(pagina, ambiente):
    page = pagina
    _entrar(page, ambiente, "membro")
    page.goto(f"{ambiente.telas_url}/frontend/html/equipes/detalhe.html?team_id={ambiente.team_id}")
    page.wait_for_load_state("networkidle")
    assert page.is_hidden("#memberAddForm")


def test_confirmacao_de_exclusao_e_do_site(pagina, ambiente):
    """A exclusão pede confirmação na janela do site (#195); cancelar não apaga."""
    page = pagina
    _entrar(page, ambiente, "lider")
    doc_id = _enviar_documento(page, ambiente, "Para cancelar a exclusao")
    page.wait_for_selector("#deleteDocBtn", state="visible")
    page.on("dialog", lambda d: (_ for _ in ()).throw(AssertionError("caixa do navegador apareceu")))
    page.click("#deleteDocBtn")
    page.wait_for_selector(".sm-confirmacao__janela")
    page.keyboard.press("Escape")
    assert page.locator(".sm-confirmacao").count() == 0
    page.reload()
    page.wait_for_selector(f".doc-card[data-doc-id='{doc_id}']")


def test_lote_mostra_resultado_individual_e_link(pagina, ambiente):
    page = pagina
    _entrar(page, ambiente, "lider")
    page.goto(f"{ambiente.telas_url}/frontend/html/documentos/censurar.html")
    pdf = gerar_pdf_texto(["Contrato de teste para processamento em lote", "CPF 529.982.247-25"])
    page.set_input_files("#batchUploadInput", [
        {"name": "primeiro.pdf", "mimeType": "application/pdf", "buffer": pdf},
        {"name": "invalido.pdf", "mimeType": "application/pdf", "buffer": b"nao-e-pdf"},
        {"name": "segundo.pdf", "mimeType": "application/pdf", "buffer": pdf},
    ])
    page.select_option("#batchTeamSelect", str(ambiente.team_id))
    page.click("#batchSendBtn")
    page.wait_for_selector("#batchResults li:has-text('invalido.pdf'):has-text('Recusado')")
    page.wait_for_selector("#batchResults li:has-text('primeiro.pdf'):has-text('Concluído')", timeout=60000)
    page.wait_for_selector("#batchResults li:has-text('segundo.pdf'):has-text('Concluído')", timeout=60000)
    assert page.locator("#batchResults a[href^='censurados.html?doc_id=']").count() == 2


def test_dashboard_filtra_e_exporta_relatorios_reais(pagina, ambiente):
    from datetime import UTC, datetime

    page = pagina
    _entrar(page, ambiente, "lider")
    titulo = "Contrato relatorio ficticio"
    _enviar_documento(page, ambiente, titulo)
    page.goto(f"{ambiente.telas_url}/frontend/html/dashboard.html")
    dia = datetime.now(UTC).date().isoformat()
    page.locator(f"#dashboardTeam option[value='{ambiente.team_id}']").wait_for(state="attached")
    page.select_option("#dashboardTeam", str(ambiente.team_id))
    page.fill("#dashboardFrom", dia)
    page.fill("#dashboardTo", dia)
    with page.expect_response(lambda r: "/dashboard/overview?" in r.url and r.status == 200):
        page.locator("#dashboardFilters button[type=submit]").click()
    page.locator("#chartEvolucaoEquipe", has_text=EQUIPE).wait_for()
    page.locator("#docList", has_text=titulo).wait_for()
    for botao, sufixo in (("#dashboardCsv", ".csv"), ("#dashboardPdf", ".pdf")):
        with page.expect_download() as download:
            page.click(botao)
        arquivo = download.value
        assert arquivo.suggested_filename.endswith(sufixo)
        assert arquivo.path().stat().st_size > 0


def test_lixeira_opcional_e_restauracao_no_navegador(pagina, tmp_path):
    from tests_interface.servidores import Ambiente

    amb = Ambiente(tmp_path)
    amb.env["SAFEMASK_RETENCAO_DOCUMENTOS_DIAS"] = "7"
    amb.iniciar()
    try:
        _entrar(pagina, amb, "lider")
        titulo = "Documento ficticio para lixeira"
        doc_id = _enviar_documento(pagina, amb, titulo)
        pagina.wait_for_selector("#deleteDocBtn:has-text('Mover para lixeira')")
        pagina.click("#deleteDocBtn")
        pagina.locator(".sm-confirmacao__janela").get_by_role("button", name="Mover para lixeira").click()
        pagina.locator(f".doc-card[data-doc-id='{doc_id}']").wait_for(state="detached")
        pagina.locator("#trashPanel summary").click()
        item = pagina.locator("#trashList article", has_text=titulo)
        item.get_by_role("button", name="Restaurar").click()
        pagina.locator(".sm-confirmacao__janela").get_by_role("button", name="Restaurar").click()
        pagina.locator(f".doc-card[data-doc-id='{doc_id}']").wait_for()
        item.wait_for(state="detached")
    finally:
        amb.encerrar()


def test_upload_responde_404_sem_perder_revisao(pagina, ambiente):
    """#234: rota indisponível (HTML do proxy), sem tratar como erro de PDF."""
    page = pagina
    _entrar(page, ambiente, "lider")
    pdf = gerar_pdf_texto(["Contrato de teste da interface", "CPF 529.982.247-25"])
    page.goto(f"{ambiente.telas_url}/frontend/html/documentos/censurar.html")
    page.set_input_files("#documentInput", {"name": "teste.pdf", "mimeType": "application/pdf", "buffer": pdf})
    page.click("#censorStartBtn")
    page.wait_for_selector(".finding-item")
    page.locator("#teamPicker label", has_text=EQUIPE).click()
    page.fill("#docTitleInput", "Revisao preservada")
    page.route("**/documentos/upload", lambda route: route.fulfill(
        status=404, content_type="text/html", body="<html>Not Found</html>",
    ))
    page.click("#saveCensoredDocBtn")
    page.wait_for_selector("#reviewFeedback", state="visible")
    assert "Rota de upload indisponível (404)" in page.inner_text("#reviewFeedback")
    assert page.input_value("#docTitleInput") == "Revisao preservada"
    assert page.locator(".finding-item").count() == 1
    assert page.is_visible("#saveCensoredDocBtn")
    assert "censurar.html" in page.url


def test_upload_nao_redireciona_em_resposta_sem_documento(pagina, ambiente):
    """Um 2xx incorreto não confirma persistência nem entrega."""
    page = pagina
    _entrar(page, ambiente, "lider")
    page.goto(f"{ambiente.telas_url}/frontend/html/documentos/censurar.html")
    pdf = gerar_pdf_texto(["Contrato de teste da interface", "CPF 529.982.247-25"])
    page.set_input_files("#documentInput", {"name": "teste.pdf", "mimeType": "application/pdf", "buffer": pdf})
    page.click("#censorStartBtn")
    page.wait_for_selector(".finding-item")
    page.locator("#teamPicker label", has_text=EQUIPE).click()
    page.route("**/documentos/upload", lambda route: route.fulfill(status=200, json={}))
    page.click("#saveCensoredDocBtn")
    page.wait_for_selector("#reviewFeedback", state="visible", timeout=4000)
    assert "Resposta de upload inválida" in page.inner_text("#reviewFeedback")
    assert "censurar.html" in page.url

def test_revisao_achado_obrigatorio_nao_pode_ser_desmarcado(pagina, ambiente):
    page = pagina
    _entrar(page, ambiente, "lider")
    def analise(route):
        dados = route.fetch().json()
        dados["achados"][0]["obrigatorio"] = True
        route.fulfill(json=dados)

    page.route("**/documentos/analisar", analise)
    page.goto(f"{ambiente.telas_url}/frontend/html/documentos/censurar.html")
    pdf = gerar_pdf_texto(["Contrato ficticio de teste", "CPF 529.982.247-25"])
    page.set_input_files("#documentInput", {"name": "teste.pdf", "mimeType": "application/pdf", "buffer": pdf})
    page.click("#censorStartBtn")
    page.wait_for_selector(".finding-item")
    caixa = page.locator(".finding-item input")
    assert caixa.is_checked() and caixa.is_disabled()
    caixa.evaluate("(el) => { el.checked = false; el.dispatchEvent(new Event('change', {bubbles:true})); }")
    assert caixa.is_checked()
    assert page.inner_text("#findingsCount") == "1 de 1 marcados"
