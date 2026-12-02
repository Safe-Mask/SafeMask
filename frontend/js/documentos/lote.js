/* Lote: envia uma vez, acompanha os IDs e permite reprocessar falhas. */
(() => {
    'use strict';
    const input = document.getElementById('batchUploadInput');
    const equipe = document.getElementById('batchTeamSelect');
    const nivel = document.getElementById('batchSecurityLevel');
    const enviar = document.getElementById('batchSendBtn');
    const resultados = document.getElementById('batchResults');
    const feedback = document.getElementById('batchFeedback');
    const MAX = 50;
    const labels = {AGUARDANDO: 'Aguardando', PROCESSANDO: 'Processando', CONCLUIDO: 'Concluído', ERRO: 'Erro', RECUSADO: 'Recusado', INDISPONIVEL: 'Indisponível'};
    const pendentes = new Set(['AGUARDANDO', 'PROCESSANDO']);
    let itens = [], enviando = false, consultando = false, timer = null;
    const reprocessando = new Set();
    const temPendencia = () => itens.some(i => pendentes.has(i.status));

    function atualizarBotao() {
        const ocupado = enviando || temPendencia() || reprocessando.size > 0;
        input.disabled = equipe.disabled = nivel.disabled = ocupado;
        enviar.disabled = ocupado || !input.files.length || input.files.length > MAX || !equipe.value;
    }
    function setEquipes(equipes) {
        const atual = equipe.value || new URLSearchParams(window.location.search).get('equipe') || '';
        const vazio = document.createElement('option');
        vazio.value = ''; vazio.textContent = equipes.length ? 'Selecione uma equipe' : 'Nenhuma equipe disponível';
        const opcoes = equipes.map(item => {
            const opcao = document.createElement('option'); opcao.value = String(item.id); opcao.textContent = item.nome; return opcao;
        });
        equipe.replaceChildren(vazio, ...opcoes);
        equipe.value = opcoes.some(o => o.value === atual) ? atual : '';
        atualizarBotao();
    }
    window.SafeMaskLote = {setEquipes};
    function tokenAtual() {
        const token = localStorage.getItem('token');
        if (!token) window.location.href = '../auth/login.html';
        return token;
    }
    function tratarAuth(response) {
        if (response.status !== 401) return true;
        localStorage.removeItem('token'); window.location.href = '../auth/login.html'; return false;
    }
    function renderizar() {
        resultados.replaceChildren(...itens.map(item => {
            const linha = document.createElement('li');
            const nome = document.createElement('strong'); nome.textContent = item.nome;
            const status = document.createElement('span');
            status.className = item.status === 'CONCLUIDO' ? 'pill ok' : 'pill wait';
            status.textContent = labels[item.status] || 'Indisponível'; linha.append(nome, status);
            const idValido = Number.isInteger(item.doc_id) && item.doc_id > 0;
            if (item.status === 'CONCLUIDO' && idValido) {
                const link = document.createElement('a'); link.href = `censurados.html?doc_id=${item.doc_id}`;
                link.textContent = 'Ver documento censurado'; link.className = 'ghost-button'; linha.append(link);
            }
            if (item.motivo) {
                const p = document.createElement('p'); p.textContent = item.motivo; linha.append(p);
            }
            if (item.status === 'ERRO' && item.pode_reprocessar && idValido) {
                const botao = document.createElement('button'); botao.type = 'button'; botao.className = 'ghost-button';
                botao.textContent = 'Reprocessar'; botao.disabled = reprocessando.has(item.doc_id);
                botao.addEventListener('click', () => reprocessar(item)); linha.append(botao);
            }
            return linha;
        }));
        atualizarBotao();
    }
    function agendarConsulta(atraso = 1800) {
        clearTimeout(timer);
        if (temPendencia()) timer = setTimeout(consultar, atraso);
    }
    async function consultar() {
        if (consultando || !temPendencia()) return;
        const token = tokenAtual(); if (!token) return;
        consultando = true;
        let atraso = 1800;
        try {
            const params = new URLSearchParams();
            itens.filter(i => pendentes.has(i.status)).forEach(i => params.append('doc_ids', String(i.doc_id)));
            const r = await fetch(`${API_ROOT}/documentos/fila/status?${params}`, {headers: {Authorization: `Bearer ${token}`}});
            if (!tratarAuth(r)) { atraso = null; return; }
            if (!r.ok) throw new Error('Consulta indisponível.');
            const data = await r.json(); const atual = new Map(data.itens.map(i => [i.doc_id, i]));
            itens = itens.map(i => atual.has(i.doc_id) ? {...i, ...atual.get(i.doc_id)} : i);
            feedback.textContent = temPendencia() ? 'Processamento em andamento.' : 'Processamento encerrado. Confira o resultado de cada arquivo.';
            renderizar();
        } catch (_erro) {
            feedback.textContent = 'Não foi possível consultar o andamento. Uma nova consulta será feita automaticamente.'; atraso = 5000;
        } finally { consultando = false; if (atraso !== null) agendarConsulta(atraso); }
    }
    async function enviarLote() {
        if (enviando || temPendencia() || reprocessando.size) return;
        const arquivos = Array.from(input.files);
        if (!arquivos.length || arquivos.length > MAX || !equipe.value) {feedback.textContent = 'Selecione de 1 a 50 arquivos e uma equipe.'; return;}
        const token = tokenAtual(); if (!token) return;
        enviando = true; atualizarBotao(); feedback.textContent = 'Enviando os arquivos. Aguarde...';
        const form = new FormData(); arquivos.forEach(a => form.append('files', a));
        form.append('team_id', equipe.value); form.append('nivel_seguranca', nivel.value);
        try {
            const r = await fetch(`${API_ROOT}/documentos/upload/lote`, {method: 'POST', headers: {Authorization: `Bearer ${token}`}, body: form});
            if (!tratarAuth(r)) return;
            const data = await r.json();
            if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'O lote não foi aceito.');
            itens = data.itens; input.value = ''; // não reenviar inadvertidamente
            feedback.textContent = temPendencia() ? 'Lote recebido. Os arquivos aceitos serão processados no servidor.' : 'Nenhum arquivo ficou aguardando processamento.';
            renderizar(); agendarConsulta();
        } catch (erro) { feedback.textContent = `Não foi possível confirmar o envio: ${erro.message} Confira os documentos da equipe antes de reenviar.`; }
        finally { enviando = false; atualizarBotao(); }
    }
    async function reprocessar(item) {
        if (reprocessando.has(item.doc_id)) return;
        const token = tokenAtual(); if (!token) return;
        reprocessando.add(item.doc_id); renderizar();
        try {
            const r = await fetch(`${API_ROOT}/documentos/fila/${item.doc_id}/reprocessar`, {method: 'POST', headers: {Authorization: `Bearer ${token}`}});
            if (!tratarAuth(r)) return;
            const data = await r.json();
            if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Não foi possível reprocessar.');
            itens = itens.map(i => i.doc_id === item.doc_id ? {...i, ...data, motivo: null, pode_reprocessar: false} : i);
            feedback.textContent = 'Documento devolvido à fila.'; agendarConsulta();
        } catch (erro) { feedback.textContent = erro.message; }
        finally { reprocessando.delete(item.doc_id); renderizar(); }
    }
    input.addEventListener('change', () => {feedback.textContent = input.files.length > MAX ? 'Selecione no máximo 50 arquivos por lote.' : ''; atualizarBotao();});
    equipe.addEventListener('change', atualizarBotao);
    enviar.addEventListener('click', enviarLote);
    window.addEventListener('beforeunload', () => clearTimeout(timer));
    atualizarBotao();
})();
