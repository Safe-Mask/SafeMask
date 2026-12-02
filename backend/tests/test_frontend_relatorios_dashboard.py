"""Exercita os scripts reais do painel em DOM simulado (sem abrir navegador)."""

import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]


def test_controles_do_dashboard_existem():
    texto = (RAIZ / "frontend/html/dashboard.html").read_text(encoding="utf-8")
    for id_ in ("dashboardFilters", "dashboardTeam", "dashboardFrom", "dashboardTo",
                "dashboardClear", "dashboardCsv", "dashboardPdf", "priorityList",
                "chartEvolucaoEquipe", "dashboardFeedback"):
        assert f'id="{id_}"' in texto


def test_scripts_aplicam_mesmo_recorte_e_exportam_sem_token_na_url():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js necessário para exercitar os scripts de interface")
    script = r"""
const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
class Element {
    constructor() { this.value = ''; this.events = {}; this.style = {}; this.disabled = false; }
    addEventListener(name, fn) { this.events[name] = fn; }
    replaceChildren(...children) { this.children = children; }
    appendChild(child) { (this.children ||= []).push(child); }
    click() {}
    remove() {}
}
const elements = {}, events = {}, requests = [];
const doc = {
    getElementById: id => elements[id] ||= new Element(),
    createElement: () => new Element(), body: new Element(),
    addEventListener: (name, fn) => events[name] = fn,
    dispatchEvent: evt => events[evt.type]?.(evt),
};
const dashboard = {
    usuario:{nome:'Ana'}, metrics:{total_documentos:2, documentos_censurados:1, documentos_nivel_alto:1},
    equipes:[{nome:'Equipe A', team_id:1, documentos:2}],
    equipes_disponiveis:[{nome:'Equipe A', team_id:1}, {nome:'Equipe B', team_id:2}],
    documentos_recentes:[{nome_original:'Doc', nivel_seguranca:4, status_processamento:'PROCESSANDO'}],
    documentos_prioritarios:[{nome_original:'Doc', nivel_seguranca:4, status_processamento:'PROCESSANDO'}],
};
const conformidade = {
    tarjas_por_tipo:[], por_mes:[], negados:{visivel:true,dias:28,total:0,por_acao:[]},
    por_equipe:[{nome:'Equipe A', team_id:1, por_mes:[{mes:'2025-02',documentos:2,tarjas:3,censurados:1,nivel_alto:1}]}],
};
const ctx=vm.createContext({ document:doc, window:{location:{}}, localStorage:{getItem:()=> 'token-secreto',setItem(){},removeItem(){}},
    API_ROOT:'https://api.example.test', URLSearchParams, Math, Date, console,
    CustomEvent:class{constructor(type,options){this.type=type;this.detail=options.detail;}},
    URL:{createObjectURL:()=> 'blob:local',revokeObjectURL(){}}, setTimeout:fn=>fn(),
    fetch:async (url, options)=>{requests.push({url,headers:options.headers});
        return {ok:true,status:200,json:async()=>url.includes('conformidade')?conformidade:dashboard,blob:async()=>({})};},
});
const get=id=>doc.getElementById(id);
(async()=>{
    for(const name of ['dashboard.js','conformidade.js']) vm.runInContext(fs.readFileSync('frontend/js/'+name,'utf8'),ctx);
    await new Promise(setImmediate);
    get('dashboardTeam').value='1';get('dashboardFrom').value='2025-02-01';get('dashboardTo').value='2025-02-28';
    await get('dashboardFilters').events.submit({preventDefault(){}});
    await new Promise(setImmediate);
    for(const route of ['overview','conformidade']){
        const hit=requests.find(r=>r.url.includes('/dashboard/'+route+'?')&&r.url.includes('team_id=1'));
        assert(hit&&hit.url.includes('data_inicio=2025-02-01')&&hit.url.includes('data_fim=2025-02-28'));
        assert.equal(hit.headers.Authorization,'Bearer token-secreto');
    }
    assert.match(get('priorityList').innerHTML,/Proteção máxima/);
    assert.match(get('docList').innerHTML,/Processando/);
    assert.match(get('chartEvolucaoEquipe').innerHTML,/Equipe A/);
    for(const [id,ext] of [['dashboardCsv','csv'],['dashboardPdf','pdf']]){
        assert.equal(get(id).disabled,false); await get(id).events.click();
        const hit=requests.find(r=>r.url.includes('/dashboard/relatorios/'+ext+'?'));
        assert(hit&&hit.url.includes('team_id=1')&&hit.url.includes('data_fim=2025-02-28'));
        assert.equal(hit.headers.Authorization,'Bearer token-secreto');assert(!hit.url.includes('token-secreto'));
    }
    const total=requests.length;get('dashboardFrom').value='2025-03-01';
    await get('dashboardFilters').events.submit({preventDefault(){}});
    assert.equal(requests.length,total);
})().catch(err=>{console.error(err);process.exitCode=1;});
"""
    result = subprocess.run([node, "-e", script], cwd=RAIZ, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
