"""Fluxo de aprovação no navegador com API, banco e usuários fictícios."""
from urllib.parse import urlparse

from playwright.sync_api import expect

from tests_interface import servidores
from tests_interface.test_fluxo_principal import _entrar, _enviar_documento


def test_aprovacao_dois_lideres_e_supervisor(pagina, tmp_path, monkeypatch):
    page = pagina
    # Não carregar fontes/recursos externos ou acessar o backend publicado.
    page.route("**/*", lambda route: route.continue_() if urlparse(route.request.url).hostname in
               ("127.0.0.1", "localhost") else route.abort())
    monkeypatch.setitem(servidores.CONTAS, "lider2", ("Líder fictício B", "lider2.ui@safemask.example.com"))
    monkeypatch.setitem(servidores.CONTAS, "supervisor", ("Supervisor fictício", "supervisor.ui@safemask.example.com"))
    monkeypatch.setattr(servidores, "SEMEAR", servidores.SEMEAR + """
for cargo, nome, email in [
    ("lider", "Líder fictício B", "lider2.ui@safemask.example.com"),
    ("supervisor", "Supervisor fictício", "supervisor.ui@safemask.example.com"),
]:
    u = Usuario(nome=nome, email=email, senha_hash=hash_senha("SenhaDeTeste123!"), organizacao_id=org.organizacao_id)
    db.add(u); db.flush()
    db.add(UsuarioEquipe(user_id=u.user_id, team_id=equipe.team_id, cargo_id=cargos[cargo].cargo_id))
db.commit()
""")
    amb = servidores.Ambiente(tmp_path)
    amb.env.update(SAFEMASK_EXIGIR_APROVACAO_DESMASCARAMENTO="true", SAFEMASK_NIVEL_MIN_DESCENSURA="3",
                   AUDITORIA_EXPURGO_INTERVALO_HORAS="0", SAFEMASK_MODO_EMPRESA="false")
    amb.iniciar()
    try:
        _entrar(page, amb, "lider")
        doc_id = _enviar_documento(page, amb, "Aprovação de documento fictício")
        url = f"{amb.telas_url}/frontend/html/documentos/descensura.html?doc_id={doc_id}"
        page.goto(url)
        expect(page.locator("#approvalPanel")).to_be_visible(timeout=5000)
        expect(page.locator("#startRedactionBtn")).to_be_disabled()
        expect(page.locator("#metaIntegrity")).to_contain_text("Verificado")
        page.select_option("#approvalReason", "verificacao")
        page.get_by_role("button", name="Solicitar aprovação").click()
        expect(page.locator("#approvalRequests")).to_contain_text("Pendente")
        assert page.get_by_role("button", name="Aprovar", exact=True).count() == 0

        _entrar(page, amb, "lider2")
        page.goto(url)
        page.get_by_role("button", name="Aprovar", exact=True).click()
        page.locator(".sm-confirmacao__janela").get_by_role("button", name="Aprovar", exact=True).click()
        expect(page.locator("#approvalRequests")).to_contain_text("Aprovada")
        expect(page.locator("#startRedactionBtn")).to_be_disabled()  # aprovação do outro

        _entrar(page, amb, "lider")
        page.goto(url)
        expect(page.locator("#startRedactionBtn")).to_be_enabled()
        with page.expect_download() as descarga:
            page.click("#startRedactionBtn")
        assert descarga.value.path().stat().st_size > 0

        _entrar(page, amb, "supervisor")
        page.goto(url)
        expect(page.locator("#approvalVersion")).to_contain_text("parcial")
        expect(page.locator("#startRedactionBtn")).to_be_disabled()
        assert page.get_by_role("button", name="Aprovar", exact=True).count() == 0
        page.select_option("#approvalReason", "auditoria")
        page.get_by_role("button", name="Solicitar aprovação").click()
        expect(page.locator("#approvalRequests")).to_contain_text("Pendente")

        _entrar(page, amb, "lider2")
        page.goto(url)
        pedido_pendente = page.locator("#approvalRequests li").filter(has_text="Pendente")
        pedido_pendente.get_by_role("button", name="Recusar", exact=True).click()
        page.locator(".sm-confirmacao__janela").get_by_role("button", name="Recusar", exact=True).click()
        expect(page.locator("#approvalRequests")).to_contain_text("Recusada")
        pedido_aprovado = page.locator("#approvalRequests li").filter(has_text="Aprovada")
        pedido_aprovado.get_by_role("button", name="Revogar", exact=True).click()
        page.locator(".sm-confirmacao__janela").get_by_role("button", name="Revogar", exact=True).click()
        expect(page.locator("#approvalRequests")).to_contain_text("Revogada")

        _entrar(page, amb, "lider")
        page.goto(url)
        expect(page.locator("#approvalRequests")).to_contain_text("Revogada")
        expect(page.locator("#startRedactionBtn")).to_be_disabled()
    finally:
        amb.encerrar()


def test_gate_desativado_compatibilidade_e_erros(pagina, tmp_path):
    page = pagina
    page.route("**/*", lambda route: route.continue_() if urlparse(route.request.url).hostname in
               ("127.0.0.1", "localhost") else route.abort())
    amb = servidores.Ambiente(tmp_path)
    amb.env.update(SAFEMASK_EXIGIR_APROVACAO_DESMASCARAMENTO="false",
                   AUDITORIA_EXPURGO_INTERVALO_HORAS="0", SAFEMASK_MODO_EMPRESA="false")
    amb.iniciar()
    try:
        _entrar(page, amb, "lider")
        doc_id = _enviar_documento(page, amb, "Compatibilidade fictícia")
        url = f"{amb.telas_url}/frontend/html/documentos/descensura.html?doc_id={doc_id}"
        page.goto(url)
        expect(page.locator("#startRedactionBtn")).to_be_enabled()
        expect(page.locator("#approvalPanel")).to_be_hidden()
        expect(page.locator("#metaIntegrity")).to_contain_text("Verificado")

        # O endpoint de um backend anterior não existe; a UI não inventa
        # autorização, continua usando o caminho histórico, validado na API.
        rota = "**/solicitacoes-desmascaramento"
        status = 404

        def resposta_simulada(route):
            resposta = route.fetch()
            route.fulfill(response=resposta, status=status,
                          json={"detail": "<img src=x onerror=alert(1)> SIGILO"})

        page.route(rota, resposta_simulada)
        page.reload()
        expect(page.locator("#startRedactionBtn")).to_be_enabled()
        expect(page.locator("#approvalPanel")).to_be_hidden()

        # Erros de política não são interpretados como autorização.
        for status, mensagem in (
            (403, "não é permitida"),
            (409, "mudou ou está ocupada"),
            (503, "está indisponível"),
        ):
            with page.expect_response(lambda r, codigo=status: "solicitacoes-desmascaramento" in r.url
                                      and r.status == codigo):
                page.reload()
            expect(page.locator("#approvalPanel")).to_be_visible()
            expect(page.locator("#approvalError")).to_contain_text(mensagem)
            expect(page.locator("#startRedactionBtn")).to_be_disabled()
            expect(page.locator("#approvalRequestForm")).to_be_hidden()
            assert "SIGILO" not in page.locator("#approvalPanel").inner_text()
            assert page.locator("#approvalPanel img").count() == 0
            expect(page.locator("#metaIntegrity")).to_contain_text("Verificado")

        page.unroute(rota, resposta_simulada)
        page.click("#approvalRefresh")
        expect(page.locator("#approvalPanel")).to_be_hidden()
        expect(page.locator("#startRedactionBtn")).to_be_enabled()

        status = 401
        page.route(rota, resposta_simulada)
        page.reload()
        page.wait_for_url("**/auth/login.html")
        assert page.evaluate("localStorage.getItem('token')") is None
    finally:
        amb.encerrar()
