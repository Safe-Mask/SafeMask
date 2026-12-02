"""Fluxo de lote via JavaScript real com DOM/fetch mínimos e sem rede externa."""
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
TELA = RAIZ / "frontend/html/documentos/censurar.html"
SCRIPT = RAIZ / "frontend/js/documentos/lote.js"


def test_tela_tem_fluxo_de_lote_separado_do_individual():
    html = TELA.read_text(encoding="utf-8")
    assert 'id="batchUploadInput"' in html and 'multiple' in html
    assert 'id="batchTeamSelect"' in html
    assert 'id="batchSendBtn"' in html
    assert 'id="batchResults"' in html
    assert 'js/documentos/lote.js' in html
    assert 'id="documentInput"' in html and 'id="saveCensoredDocBtn"' in html


def test_js_envia_lote_e_acompanha_status_sem_reenviar_arquivos():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js ausente")
    codigo = r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
class El {
    constructor(tag) { this.tag=tag; this.children=[]; this.listeners={}; this._value=''; this.files=[]; this.textContent=''; this.disabled=false; }
    get value() { return this._value; }
    set value(v) { this._value=v; if(this.tag==='batchUploadInput'&&!v)this.files=[]; }
    append(...els) { this.children.push(...els); }
    replaceChildren(...els) { this.children=els; }
    addEventListener(event, callback) { this.listeners[event]=callback; }
}
const ids=['batchUploadInput','batchTeamSelect','batchSecurityLevel','batchSendBtn','batchResults','batchFeedback'];
const els=Object.fromEntries(ids.map(id=>[id,new El(id)])), timers=[], chamadas=[];
const respostas=[
 {ok:true,status:202,json:async()=>({itens:[{nome:'bom.pdf',doc_id:17,status:'AGUARDANDO',motivo:null},{nome:'<script>.pdf',doc_id:null,status:'RECUSADO',motivo:'PDF inválido'},{nome:'falha.pdf',doc_id:18,status:'AGUARDANDO',motivo:null}]})},
 {ok:true,status:200,json:async()=>({itens:[{doc_id:17,status:'PROCESSANDO',motivo:null},{doc_id:18,status:'ERRO',motivo:'Falha no arquivo',pode_reprocessar:true}]})},
 {ok:true,status:200,json:async()=>({itens:[{doc_id:17,status:'CONCLUIDO',motivo:null}]})},
];
const ctx={document:{getElementById:id=>els[id],createElement:tag=>new El(tag)},window:{location:{href:'',search:''},addEventListener:()=>{}},localStorage:{getItem:()=> 'token-teste',removeItem:()=>{}},API_ROOT:'https://teste.local',URLSearchParams,FormData:class {constructor(){this.fields=[];}append(k,v){this.fields.push([k,v]);}},fetch:async(url,opts)=>{chamadas.push({url,opts});return respostas.shift();},setTimeout:fn=>{timers.push(fn);return timers.length;},clearTimeout:()=>{}};
(async()=>{
   vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
   ctx.window.SafeMaskLote.setEquipes([{id:12,nome:'Equipe de teste'}]);
   els.batchUploadInput.files=[{name:'bom.pdf'},{name:'<script>.pdf'},{name:'falha.pdf'}]; els.batchTeamSelect.value='12'; els.batchSecurityLevel.value='3';
   els.batchUploadInput.listeners.change(); await els.batchSendBtn.listeners.click();
   assert.equal(chamadas[0].url,'https://teste.local/documentos/upload/lote');
   assert.equal(chamadas[0].opts.method,'POST');
   assert.equal(chamadas[0].opts.body.fields.filter(([k])=>k==='files').length,3);
   assert.equal(chamadas[0].opts.body.fields.find(([k])=>k==='team_id')[1],'12');
   assert.equal(els.batchSendBtn.disabled,true);
   await timers.shift()(); await timers.shift()();
   const flatten=node=>[node,...node.children.flatMap(flatten)], rows=flatten(els.batchResults), texts=rows.map(n=>n.textContent).join(' ');
   assert.match(texts,/Concluído/); assert.match(texts,/Recusado/); assert.match(texts,/Falha no arquivo/);
   assert.ok(rows.some(n=>n.tag==='a'&&n.href==='censurados.html?doc_id=17'));
   assert.ok(rows.some(n=>n.tag==='button'&&n.textContent==='Reprocessar'));
   assert.equal(chamadas.length,3);
   assert.ok(chamadas.slice(1).every(c=>c.url.includes('/documentos/fila/status?')&&!c.opts.method));
   assert.equal(els.batchUploadInput.files.length,0); assert.equal(els.batchSendBtn.disabled,true);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    resultado = subprocess.run([node, "-e", codigo, str(SCRIPT)], capture_output=True, text=True, timeout=15)
    assert resultado.returncode == 0, resultado.stderr
