"""Erros de integridade nunca aparecem como sucesso no histórico."""
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]


def test_historico_exibe_erro_e_acoes_novas():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js indisponível")
    script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const els = {};
const ctx = vm.createContext({
  document: {getElementById(id) {return els[id] ||= {addEventListener(){}};}},
  window: {AppShell:{Sessao:{getToken:()=>null,limpar(){}}},location:{}},
  API_ROOT:'https://example.test', Date, URLSearchParams, console
});
vm.runInContext(fs.readFileSync('frontend/js/auditoria/historico.js','utf8'),ctx);
vm.runInContext(`renderEvents({total:4,pagina:1,paginas:1,eventos:[
  {acao:'ver_censurado',resultado:'erro'},
  {acao:'convite_empresa',resultado:'sucesso'},
  {acao:'restaurar_documento',resultado:'negado'},
  {acao:'ver_original',resultado:'inesperado'}
]})`,ctx);
const html = els.eventsBody.innerHTML;
assert.equal((html.match(/✓ Sucesso/g)||[]).length,1);
assert.match(html,/Erro/);
assert.match(html,/Negado/);
assert.match(html,/Desconhecido/);
assert.match(html,/Emitiu convite/);
assert.match(html,/Restaurou documento/);
"""
    result = subprocess.run([node, "-e", script], cwd=RAIZ, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
