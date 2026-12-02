// Sidebar, topbar e dropdown pertencem ao app-shell.js.
const userNameElement = document.getElementById('userName');
const userIcon = document.getElementById('userIcon');
const API_URL = `${API_ROOT}/dashboard/overview`;





const teamList = document.getElementById('teamList');
const docList = document.getElementById('docList');
const barChartTeams = document.getElementById('barChartTeams');
const processingDonut = document.getElementById('processingDonut');
const processingLegend = document.getElementById('processingLegend');
const mindmapContainer = document.getElementById('mindmapContainer');
const priorityList = document.getElementById('priorityList');
const filterForm = document.getElementById('dashboardFilters');
const filterTeam = document.getElementById('dashboardTeam');
const filterFrom = document.getElementById('dashboardFrom');
const filterTo = document.getElementById('dashboardTo');
const filterFeedback = document.getElementById('dashboardFeedback');
const exportCsv = document.getElementById('dashboardCsv');
const exportPdf = document.getElementById('dashboardPdf');
let requestVersion = 0, draftVersion = 0;
let appliedFilters = '';


function escapeHtml(value) {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/\"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function formatRelativeDate(isoString) {
    if (!isoString) {
        return 'data indisponivel';
    }

    const date = new Date(isoString);
    const now = new Date();
    const diffMs = now - date;

    if (Number.isNaN(date.getTime())) {
        return 'data invalida';
    }

    const minutes = Math.floor(diffMs / 60000);
    if (minutes < 1) return 'agora';
    if (minutes < 60) return `ha ${minutes} minuto(s)`;

    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `ha ${hours} hora(s)`;

    const days = Math.floor(hours / 24);
    return `ha ${days} dia(s)`;
}

function statusBySecurityLevel(level) {
    const labels = {1: 'Básico', 2: 'Proteção média', 3: 'Proteção alta', 4: 'Proteção máxima'};
    return {label: labels[level] ? `Nível ${level} · ${labels[level]}` : 'Nível não informado',
            css: level >= 3 ? 'alert' : 'wait'};
}

function statusByProcessing(status) {
    const estados = {
        CONCLUIDO: {label: 'Concluído', css: 'ok'},
        PROCESSANDO: {label: 'Processando', css: 'wait'},
        AGUARDANDO: {label: 'Aguardando', css: 'wait'},
        ERRO: {label: 'Erro de processamento', css: 'alert'},
    };
    return estados[status] || {label: 'Estado não informado', css: 'wait'};
}

function renderTeams(teams) {
    if (!teams.length) {
        teamList.innerHTML = `
            <li>
                <strong>Nenhuma equipe encontrada</strong>
                <span>cadastre ou associe equipes para visualizar</span>
            </li>
        `;
        barChartTeams.innerHTML = '<p class="empty-message">Sem dados para exibir.</p>';
        return;
    }

    teamList.innerHTML = teams
        .slice(0, 6)
        .map((team) => `
            <li>
                <strong>${escapeHtml(team.nome)}</strong>
                <span>${team.documentos} documento(s) ativo(s)</span>
            </li>
        `)
        .join('');

    const maxDocs = Math.max(...teams.map((team) => team.documentos), 1);

    barChartTeams.innerHTML = teams
        .slice(0, 6)
        .map((team) => {
            const width = team.documentos ? Math.max(8, Math.round((team.documentos / maxDocs) * 100)) : 0;
            return `
                <div class="bar-item">
                    <span class="label">${escapeHtml(team.nome)}</span>
                    <div class="bar-track"><div class="bar" style="width: ${width}%;"></div></div>
                    <span class="value">${team.documentos}</span>
                </div>
            `;
        })
        .join('');
}

function renderRecentDocs(docs, alvo = docList, vazio = 'Nenhum documento recente') {
    if (!docs.length) {
        alvo.innerHTML = `
            <li>
                <div>
                    <strong>${escapeHtml(vazio)}</strong>
                </div>
                <span class="status wait">Vazio</span>
            </li>
        `;
        return;
    }

    alvo.innerHTML = docs
        .slice(0, 8)
        .map((doc) => {
            const nivel = statusBySecurityLevel(doc.nivel_seguranca);
            const status = statusByProcessing(doc.status_processamento);
            return `
                <li>
                    <div>
                        <strong>${escapeHtml(doc.nome_original)}</strong>
                        <p>${escapeHtml(doc.equipe_nome || 'Sem equipe')} · ${formatRelativeDate(doc.criado_em)}</p>
                    </div>
                    <div class="document-indicators"><span class="status ${nivel.css}">${nivel.label}</span>
                    <span class="status ${status.css}">${status.label}</span></div>
                </li>
            `;
        })
        .join('');
}


function renderMindmap(data) {
    const metrics = data?.metrics || {};
    const equipes = data?.equipes || [];
    if (!mindmapContainer) return;
    const totalDocs = metrics.total_documentos || 0;
    const censurados = metrics.documentos_censurados || 0;
    const nivelAlto = metrics.documentos_nivel_alto || 0;
    let html = '<div class="mindmap-root">\n';
    html += '  <div class="mindmap-node root">\n';
    html += `    <span class="node-title">SafeMask</span>\n`;
    html += `    <span class="node-meta">${totalDocs} documentos · ${equipes.length} equipes</span>\n`;
    html += '    <div class="node-badges">\n';
    html += `      <span class="badge info">Censurados: ${censurados}</span>\n`;
    html += `      <span class="badge warn">Nível máximo: ${nivelAlto}</span>\n`;
    html += `      <span class="badge neutral">Taxa: ${metrics.taxa_censura || 0}%</span>\n`;
    html += '    </div>\n  </div>\n';
    html += '  <div class="mindmap-branches">\n';
    if (equipes.length === 0) {
        html += '<div class="mindmap-empty">Nenhuma equipe encontrada</div>\n';
    } else {
        equipes.slice(0, 8).forEach(eq => {
            html += '    <div class="mindmap-branch">\n';
            html += '      <div class="mindmap-node">\n';
            html += `        <span class="node-title">${escapeHtml(eq.nome)}</span>\n`;
            html += `        <span class="node-meta">${eq.documentos} documentos</span>\n`;
            html += '        <div class="node-badges">\n';
            html += eq.documentos > 0 ? '<span class="badge ok">Ativos</span>\n' : '<span class="badge neutral">Vazio</span>\n';
            html += '        </div>\n      </div>\n    </div>\n';
        });
    }
    html += '  </div>\n</div>';
    mindmapContainer.innerHTML = html;
}


function renderProcessingChart(metrics) {
    const totalDocs = metrics.total_documentos || 0;
    const censurados = metrics.documentos_censurados || 0;
    const outros = Math.max(0, totalDocs - censurados);
    const censuradosPct = totalDocs ? Math.round(censurados / totalDocs * 100) : 0;
    const outrosPct = totalDocs ? 100 - censuradosPct : 0;
    processingDonut.style.background = `conic-gradient(#00c853 0 ${censuradosPct}%, #7a7a7a ${censuradosPct}% 100%)`;
    processingLegend.innerHTML = `
        <li><span class="dot done"></span> Concluídos: ${censuradosPct}% (${censurados})</li>
        <li><span class="dot queue"></span> Demais estados: ${outrosPct}% (${outros})</li>`;
}

function renderFilterTeams(equipes) {
    const selecionada = filterTeam.value;
    const opcao = (value, texto) => {
        const e = document.createElement('option');
        e.value = value; e.textContent = texto; return e;
    };
    filterTeam.replaceChildren(opcao('', 'Todas as minhas equipes'),
        ...equipes.map(e => opcao(String(e.team_id), e.nome)));
    filterTeam.value = selecionada;
}

function setExportEnabled(ativo) { exportCsv.disabled = !ativo; exportPdf.disabled = !ativo; }
function feedback(mensagem) { filterFeedback.textContent = mensagem; }
function comFiltros(url, filtros) { return filtros ? `${url}?${filtros}` : url; }

function readFilters() {
    const params = new URLSearchParams();
    if (filterTeam.value) params.set('team_id', filterTeam.value);
    const inicio = filterFrom.value, fim = filterTo.value;
    if (inicio || fim) {
        if (!inicio || !fim || inicio > fim) {
            feedback('Informe as duas datas, com início anterior ou igual ao fim.');
            return null;
        }
        const [a, m] = inicio.split('-').map(Number), [b, n] = fim.split('-').map(Number);
        if ((b-a)*12+n-m+1 > 24) { feedback('O período pode abranger, no máximo, 24 meses.'); return null; }
        params.set('data_inicio', inicio); params.set('data_fim', fim);
    }
    return params.toString();
}

async function applyFilters() {
    const filtros = readFilters();
    if (filtros === null) { setExportEnabled(false); return; }
    await loadDashboardData(filtros);
}

async function exportReport(formato) {
    if (!new URLSearchParams(appliedFilters).has('data_inicio')) return;
    const token = localStorage.getItem('token');
    if (!token) { window.location.href = 'auth/login.html'; return; }
    try {
        const resposta = await fetch(comFiltros(`${API_ROOT}/dashboard/relatorios/${formato}`, appliedFilters),
            {headers:{Authorization:`Bearer ${token}`}});
        if (!resposta.ok) throw new Error(`HTTP ${resposta.status}`);
        const url = URL.createObjectURL(await resposta.blob());
        const link = document.createElement('a');
        link.href = url; link.download = `relatorio-safemask.${formato}`;
        document.body.appendChild(link); link.click(); link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        feedback('Relatório exportado conforme os filtros aplicados.');
    } catch (error) {
        console.error(error); feedback('Não foi possível exportar o relatório.');
    }
}

async function loadDashboardData(filtros = '') {
    const versao = ++requestVersion, versaoCampos = draftVersion;
    setExportEnabled(false);
    const token = localStorage.getItem('token');
    if (!token) {
        window.location.href = 'auth/login.html';
        return;
    }

    try {
        const response = await fetch(comFiltros(API_URL, filtros), {
            headers: {
                Authorization: `Bearer ${token}`
            }
        });

        if (versao !== requestVersion) return;
        if (response.status === 401) {
            localStorage.removeItem('token');
            window.location.href = 'auth/login.html';
            return;
        }

        if (!response.ok) {
            throw new Error('Falha ao carregar dashboard.');
        }

        const data = await response.json();
        if (versao !== requestVersion) return;
        const backendUserName = data?.usuario?.nome;
        if (backendUserName) {
            localStorage.setItem('userName', backendUserName);
            userNameElement.textContent = backendUserName;
            userIcon.textContent = backendUserName.charAt(0).toUpperCase();
        }

        
        renderFilterTeams(data.equipes_disponiveis || data.equipes || []);
        renderTeams(data.equipes || []);
        renderRecentDocs(data.documentos_recentes || []);
        renderRecentDocs(data.documentos_prioritarios || [], priorityList, 'Nenhum documento de nível alto ou máximo');
        renderProcessingChart(data.metrics || {});
        renderMindmap(data);
        appliedFilters = filtros;
        document.dispatchEvent(new CustomEvent('safemask:dashboard-filtros', {detail:filtros}));
        if (versaoCampos !== draftVersion) {
            feedback('Clique em Aplicar filtros para atualizar os indicadores e exportar.'); return;
        }
        const periodo = new URLSearchParams(filtros).has('data_inicio');
        setExportEnabled(periodo);
        feedback(periodo ? 'Filtros aplicados. Os relatórios usam esse recorte (UTC).' : 'Para exportar, aplique as duas datas (até 24 meses).');
    } catch (error) {
        if (versao !== requestVersion) return;
        feedback('Não foi possível aplicar os filtros. Confira o período e a equipe.');
        console.error(error);
        docList.innerHTML = `
            <li>
                <div>
                    <strong>Erro ao carregar dados</strong>
                    <p>verifique se o backend esta ativo em ${API_ROOT}</p>
                </div>
                <span class="status alert">Erro</span>
            </li>
        `;
    }
}

// Sidebar, dropdown de usuario, logout e CTA sao gerenciados por app-shell.js.
filterForm.addEventListener('submit', event => { event.preventDefault(); return applyFilters(); });
document.getElementById('dashboardClear').addEventListener('click', () => {
    filterTeam.value = ''; filterFrom.value = ''; filterTo.value = ''; return applyFilters();
});
[filterTeam,filterFrom,filterTo].forEach(campo => campo.addEventListener('change', () => {
    draftVersion++; setExportEnabled(false); feedback('Clique em Aplicar filtros para atualizar os indicadores e exportar.');
}));
exportCsv.addEventListener('click', () => exportReport('csv'));
exportPdf.addEventListener('click', () => exportReport('pdf'));
renderMindmap({metrics:{},equipes:[],documentos_recentes:[]});
loadDashboardData();
