"""Equipes agrupadas pelo cargo individual de quem está autenticado."""

from tests_interface.test_fluxo_principal import _entrar


def test_equipes_agrupadas_pelo_cargo_do_vinculo(pagina, ambiente):
    page = pagina
    _entrar(page, ambiente, "lider")
    # Contrato da API: o mesmo usuário pode ter cargos diferentes por equipe.
    # A cobertura real do banco está em tests/test_equipes_escopo_categorias.py.
    def overview(route):
        dados = route.fetch().json()
        dados["equipes"] = [
            {"team_id": 11, "nome": "Equipe dirigente", "descricao": "<b>texto</b>",
             "cargo_usuario": "lider", "membros": 3, "documentos": 1},
            {"team_id": 12, "nome": "Equipe integrante", "cargo_usuario": "membro",
             "membros": 2, "documentos": 0},
            {"team_id": 13, "nome": "Equipe supervisão", "cargo_usuario": "supervisor",
             "membros": 1, "documentos": 0},
            {"team_id": 15, "nome": "Equipe alias integrante", "cargo_usuario": "integrante",
             "membros": 1, "documentos": 0},
            {"team_id": 16, "nome": "Equipe alias colaborador", "cargo_usuario": "colaborador",
             "membros": 1, "documentos": 0},
            {"team_id": 14, "nome": "Equipe sem cargo", "cargo_usuario": None,
             "membros": 1, "documentos": 0},
        ]
        route.fulfill(json=dados)

    page.route("**/equipes/overview", overview)
    page.goto(f"{ambiente.telas_url}/frontend/html/equipes/equipes.html")
    page.wait_for_selector(".team-card")
    grupos = page.locator(".team-group")
    assert grupos.count() == 4
    assert grupos.locator(".team-group-title").all_text_contents() == [
        "Líder", "Supervisor", "Membro", "Sem cargo reconhecido"
    ]
    assert grupos.nth(0).locator(".team-card-link").get_attribute("href") == "detalhe.html?team_id=11"
    assert grupos.nth(1).locator(".team-card").inner_text().startswith("Equipe supervisão")
    assert grupos.nth(2).locator(".team-card strong").all_text_contents() == [
        "Equipe integrante", "Equipe alias integrante", "Equipe alias colaborador"
    ]
    assert grupos.nth(3).locator(".team-card").inner_text().startswith("Equipe sem cargo")
    assert grupos.nth(0).locator(".team-card p").inner_text() == "<b>texto</b>"
