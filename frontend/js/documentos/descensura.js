const backToDocumentsBtn = document.getElementById('backToDocumentsBtn');
const docTitle = document.getElementById('docTitle');
const docSubtitle = document.getElementById('docSubtitle');
const docAccessLabel = document.getElementById('docAccessLabel');
const docTeamLabel = document.getElementById('docTeamLabel');
const docPreviewFrame = document.getElementById('docPreviewFrame');
const docPreviewFallback = document.getElementById('docPreviewFallback');
const metaTeam = document.getElementById('metaTeam');
const metaAuthor = document.getElementById('metaAuthor');
const metaDate = document.getElementById('metaDate');
const metaSize = document.getElementById('metaSize');
const metaLevel = document.getElementById('metaLevel');
const metaStatus = document.getElementById('metaStatus');
const metaOriginal = document.getElementById('metaOriginal');
const metaIntegrity = document.getElementById('metaIntegrity');
const approvalPanel = document.getElementById('approvalPanel');
const approvalStatus = document.getElementById('approvalStatus');
const approvalError = document.getElementById('approvalError');
const approvalForm = document.getElementById('approvalRequestForm');
const approvalVersion = document.getElementById('approvalVersion');
const approvalReason = document.getElementById('approvalReason');
const approvalRefresh = document.getElementById('approvalRefresh');
const approvalRequests = document.getElementById('approvalRequests');
const openCensoredBtn = document.getElementById('openCensoredBtn');
const startRedactionBtn = document.getElementById('startRedactionBtn');

const API_DOCUMENT = `${API_ROOT}/documentos/censurados`;
const docId = Number(new URLSearchParams(window.location.search).get('doc_id'));

const storedName = localStorage.getItem('userName') || 'Usuario';
let previewObjectUrl = null;
let podeDescensurar = false;
let podeOriginal = false;
let approvalMode = 'carregando';
let approvalData = null;
let approvalKnown = false;
let approvalBusy = false;
let downloadBusy = false;

const approvalUrl = () => `${API_ROOT}/documentos/${docId}/solicitacoes-desmascaramento`;
const approvalLabels = {
    pendente: 'Pendente', aprovada: 'Aprovada', recusada: 'Recusada',
    revogada: 'Revogada', expirada: 'Expirada', invalidada: 'Invalidada',
};
const reasonLabels = {
    verificacao: 'Verificação', auditoria: 'Auditoria', atividade_autorizada: 'Atividade autorizada',
};
const actionLabels = { aprovar: 'Aprovar', recusar: 'Recusar', revogar: 'Revogar' };

function escapeHtml(value) {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function formatDate(value) {
    if (!value) {
        return '-';
    }

    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
        return '-';
    }

    return date.toLocaleString('pt-BR');
}

function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) {
        return '0 KB';
    }

    const units = ['B', 'KB', 'MB', 'GB'];
    let size = bytes;
    let unitIndex = 0;

    while (size >= 1024 && unitIndex < units.length - 1) {
        size /= 1024;
        unitIndex += 1;
    }

    return `${size.toFixed(size >= 10 || unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

function securityLabel(level) {
    const map = {
        1: 'Basico',
        2: 'Protecao media',
        3: 'Protecao alta',
        4: 'Protecao maxima',
    };

    return map[Number(level)] || 'Desconhecido';
}

function clearPreviewUrl() {
    if (previewObjectUrl) {
        URL.revokeObjectURL(previewObjectUrl);
        previewObjectUrl = null;
    }
}

function resetPage(message = 'Selecione um documento permitido para iniciar a descensura.') {
    docTitle.textContent = 'Documento indisponivel';
    docSubtitle.textContent = message;
    docAccessLabel.textContent = 'Sem dados';
    docTeamLabel.textContent = 'Equipe';
    metaTeam.textContent = '-';
    metaAuthor.textContent = '-';
    metaDate.textContent = '-';
    metaSize.textContent = '-';
    metaLevel.textContent = '-';
    metaStatus.textContent = '-';
    metaOriginal.textContent = '-';
    metaIntegrity.textContent = 'Não informada';
    podeDescensurar = podeOriginal = false;
    approvalMode = 'carregando';
    approvalData = null;
    approvalPanel.hidden = true;
    startRedactionBtn.disabled = true;
    clearPreviewUrl();
    docPreviewFrame.src = 'about:blank';
    docPreviewFallback.hidden = false;
    docPreviewFallback.innerHTML = `
        <strong>Documento indisponível</strong>
        <p>${escapeHtml(message)}</p>
    `;
}

function logoutExpired() {
    window.AppShell?.Sessao?.limpar();
    localStorage.removeItem('token');
    window.location.href = '../auth/login.html';
}

function matrizVersao() {
    return podeOriginal ? 'original' : (podeDescensurar ? 'parcial' : null);
}

function versaoAtual() {
    const versao = matrizVersao();
    return versao && approvalData?.versao_permitida === versao ? versao : null;
}

function podeBaixarAgora() {
    return !approvalBusy && !downloadBusy && podeDescensurar &&
        (approvalMode === 'livre' ||
            (approvalMode === 'exigida' && versaoAtual() && approvalData?.pode_baixar === true));
}

function atualizarBotao() {
    startRedactionBtn.disabled = !podeBaixarAgora();
    if (downloadBusy) {
        startRedactionBtn.textContent = 'Baixando...';
    } else if (!podeDescensurar) {
        startRedactionBtn.textContent = 'Sem permissão para descensura';
    } else if (approvalMode === 'carregando') {
        startRedactionBtn.textContent = 'Verificando acesso...';
    } else if (!podeBaixarAgora()) {
        startRedactionBtn.textContent = 'Descensura indisponível';
    } else {
        startRedactionBtn.textContent = podeOriginal ? 'Baixar versão original' : 'Baixar descensura parcial';
    }
}

function erroAprovacao(mensagem = '') {
    approvalError.textContent = mensagem;
    approvalError.hidden = !mensagem;
}

function textoErro(status) {
    return {
        403: 'A operação não é permitida para seu acesso atual.',
        404: 'O documento ou a solicitação não está disponível.',
        409: 'A solicitação mudou ou está ocupada. Confira o estado atualizado.',
        503: 'O serviço de aprovação está indisponível. Tente novamente mais tarde.',
    }[status] || 'Não foi possível concluir a operação de aprovação.';
}

function textoElemento(tag, texto) {
    const elemento = document.createElement(tag);
    elemento.textContent = texto;
    return elemento;
}

function renderAprovacao() {
    approvalPanel.hidden = !['exigida', 'indisponivel'].includes(approvalMode);
    approvalForm.hidden = true;
    approvalRequests.replaceChildren();
    approvalRefresh.disabled = approvalBusy;
    if (approvalMode === 'indisponivel') {
        approvalStatus.textContent = 'Não foi possível confirmar a política de descensura. Atualize antes de tentar novamente.';
        docAccessLabel.textContent = 'Descensura indisponível';
    }
    if (approvalMode === 'exigida') {
        metaOriginal.textContent = 'Guardado no servidor; exige cargo e aprovação vigente';
        const versao = versaoAtual();
        const autorizado = versao && approvalData?.pode_baixar === true;
        approvalStatus.textContent = autorizado
            ? 'Aprovação vigente para sua versão. O servidor revalida a entrega.'
            : (versao
                ? 'A descensura requer aprovação de outro líder da equipe.'
                : 'Sua matriz atual não permite solicitar uma versão. Se seu cargo mudou, reabra o documento.');
        docAccessLabel.textContent = autorizado ? 'Aprovação vigente' : 'Acesso restrito à versão censurada';
        approvalVersion.textContent = versao || '-';
        approvalForm.hidden = !(versao && approvalData?.pode_solicitar === true);
        for (const controle of approvalForm.elements) controle.disabled = approvalBusy;

        for (const item of approvalData.solicitacoes) {
            const id = item?.solicitacao_id;
            if (!Number.isSafeInteger(id) || id <= 0) continue;
            const li = document.createElement('li');
            li.append(textoElemento('strong', `Pedido #${id} · ${approvalLabels[item.estado] || 'Estado indisponível'}`));
            const versaoItem = ['original', 'parcial'].includes(item.versao) ? item.versao : 'não informada';
            li.append(textoElemento('span', `${item.proprio === true ? 'Seu pedido' : 'Pedido de outro membro'} · versão ${versaoItem}`));
            li.append(textoElemento('span', `Motivo: ${reasonLabels[item.motivo] || 'Não informado'} · válido até ${formatDate(item.expira_em)}`));
            const acoes = document.createElement('div');
            acoes.className = 'approval-actions';
            for (const acao of ['aprovar', 'recusar', 'revogar']) {
                if (!Array.isArray(item.acoes_permitidas) || !item.acoes_permitidas.includes(acao)) continue;
                // Defesa também na UI: só o servidor decide, nunca o cargo em localStorage.
                if (item.proprio === true && acao !== 'revogar') continue;
                const botao = textoElemento('button', actionLabels[acao]);
                botao.type = 'button';
                botao.className = 'ghost-button';
                botao.disabled = approvalBusy;
                botao.title = `${actionLabels[acao]} pedido #${id}`;
                botao.addEventListener('click', () => decidirAprovacao(item, acao));
                acoes.append(botao);
            }
            li.append(acoes);
            approvalRequests.append(li);
        }
        if (!approvalRequests.children.length) {
            approvalRequests.append(textoElemento('li', 'Nenhuma solicitação neste documento.'));
        }
    }
    atualizarBotao();
}

async function carregarAprovacao() {
    approvalMode = 'carregando';
    approvalData = null;
    atualizarBotao();
    const token = localStorage.getItem('token');
    if (!token) { logoutExpired(); return; }
    try {
        const resposta = await fetch(approvalUrl(), { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store' });
        if (resposta.status === 401) { logoutExpired(); return; }
        if (resposta.status === 404 && !approvalKnown) {
            // Backend anterior, sem endpoint. O download continua sob RBAC da API.
            approvalMode = 'livre';
        } else if (!resposta.ok) {
            approvalMode = 'indisponivel';
            erroAprovacao(textoErro(resposta.status));
        } else {
            const dados = await resposta.json();
            if (typeof dados.aprovacao_exigida !== 'boolean' || !Array.isArray(dados.solicitacoes) ||
                typeof dados.pode_solicitar !== 'boolean' || typeof dados.pode_baixar !== 'boolean') {
                throw new Error('Contrato de aprovação indisponível');
            }
            approvalKnown = true;
            approvalData = dados;
            approvalMode = dados.aprovacao_exigida ? 'exigida' : 'livre';
        }
    } catch {
        approvalMode = 'indisponivel';
        erroAprovacao('Não foi possível confirmar o estado da aprovação.');
    }
    renderAprovacao();
}

async function alterarAprovacao(url, payload) {
    if (approvalBusy || approvalMode !== 'exigida') return;
    const token = localStorage.getItem('token');
    if (!token) { logoutExpired(); return; }
    approvalBusy = true;
    erroAprovacao();
    renderAprovacao();
    try {
        const resposta = await fetch(url, {
            method: 'POST',
            headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        if (resposta.status === 401) { logoutExpired(); return; }
        if (!resposta.ok) erroAprovacao(textoErro(resposta.status));
        else approvalReason.value = '';
    } catch {
        erroAprovacao('Não foi possível confirmar a operação. Confira o estado atualizado.');
    } finally {
        await carregarAprovacao();
        approvalBusy = false;
        renderAprovacao();
    }
}

async function decidirAprovacao(item, acao) {
    if (approvalBusy || approvalMode !== 'exigida' ||
        !item.acoes_permitidas?.includes(acao) || (item.proprio && acao !== 'revogar')) return;
    const id = item.solicitacao_id;
    if (!Number.isSafeInteger(id) || !actionLabels[acao]) return;
    const ok = await confirmar({
        titulo: `${actionLabels[acao]} solicitação #${id}?`,
        mensagem: 'A decisão vale somente para a versão permitida pela matriz atual.',
        confirmar: actionLabels[acao], perigo: acao !== 'aprovar',
    });
    if (ok) await alterarAprovacao(`${approvalUrl()}/${id}/decisao`, { acao });
}

approvalForm.addEventListener('submit', (event) => {
    event.preventDefault();
    const versao = versaoAtual();
    const motivo = approvalReason.value;
    if (approvalData?.pode_solicitar === true && versao && Object.hasOwn(reasonLabels, motivo)) {
        alterarAprovacao(approvalUrl(), { versao, motivo });
    }
});
approvalRefresh.addEventListener('click', async () => {
    if (approvalBusy) return;
    approvalBusy = true;
    erroAprovacao();
    try { await carregarAprovacao(); }
    finally { approvalBusy = false; renderAprovacao(); }
});

async function loadDocument() {
    const token = localStorage.getItem('token');
    if (!token) {
        window.location.href = '../auth/login.html';
        return;
    }

    if (!docId) {
        resetPage('Nenhum documento foi informado na URL.');
        return;
    }

    try {
        const response = await fetch(`${API_DOCUMENT}/${docId}`, {
            headers: {
                Authorization: `Bearer ${token}`,
            },
        });

        if (response.status === 401) {
            localStorage.removeItem('token');
            window.location.href = '../auth/login.html';
            return;
        }

        if (response.status === 404) {
            avisarDepois('Você não tem permissão para acessar este documento.');
            window.location.href = 'censurados.html';
            return;
        }

        if (!response.ok) {
            throw new Error('Falha ao carregar o documento.');
        }

        const documento = await response.json();
        docTitle.textContent = documento.nome_original || 'Documento';
        docSubtitle.textContent = `${documento.equipe?.nome || 'Sem equipe'} · pronto para descensura`;
        docAccessLabel.textContent = 'Com acesso';
        docTeamLabel.textContent = documento.equipe?.nome || 'Sem equipe';
        metaTeam.textContent = documento.equipe?.nome || '-';
        metaAuthor.textContent = documento.autor_nome || storedName;
        metaDate.textContent = formatDate(documento.criado_em);
        metaSize.textContent = formatBytes(documento.tamanho_bytes);
        metaLevel.textContent = securityLabel(documento.nivel_seguranca);
        metaStatus.textContent = documento.status_processamento || '-';
        metaOriginal.textContent = 'Guardado no servidor, aberto só pelo cargo';

        podeDescensurar = Boolean(documento.pode_descensurar || documento.pode_descensura_parcial);
        startRedactionBtn.disabled = true;
        // A API decide pela matriz de acesso (nivel minimo configuravel).
        podeOriginal = Boolean(documento.pode_descensurar);
        if (podeDescensurar) {
            const cargo = documento.cargo_usuario?.nome || 'lider';
            if (podeOriginal) {
                startRedactionBtn.textContent = 'Baixar versão original';
            } else {
                startRedactionBtn.textContent = 'Baixar descensura parcial';
            }
            docAccessLabel.textContent = `Com acesso (${cargo})`;
        } else {
            startRedactionBtn.textContent = 'Sem permissão para descensura';
        }

        metaIntegrity.textContent = ({
            referencia_registrada: 'Referência registrada — ainda não verificada',
            legado_nao_verificado: 'Legado — não verificado',
            referencia_invalida: 'Referência inválida',
        })[documento.integridade_censurado] || 'Não informada';
        await carregarAprovacao();

        clearPreviewUrl();
        docPreviewFallback.hidden = false;
        docPreviewFallback.innerHTML = `
            <strong>Carregando preview</strong>
            <p>Buscando o documento para exibição segura.</p>
        `;
        docPreviewFrame.src = 'about:blank';
        docPreviewFrame.onload = null;

        if (documento.preview_url) {
            const previewResponse = await fetch(`${API_ROOT}${documento.preview_url}`, {
                headers: {
                    Authorization: `Bearer ${token}`,
                },
            });

            if (previewResponse.ok) {
                const integridade = previewResponse.headers.get('X-SafeMask-Integridade');
                if (integridade === 'verificado') metaIntegrity.textContent = 'Verificado nesta entrega';
                else if (integridade === 'legado-nao-verificado') metaIntegrity.textContent = 'Legado — não verificado';
                const blob = await previewResponse.blob();
                previewObjectUrl = URL.createObjectURL(blob);
                docPreviewFrame.onload = () => {
                    docPreviewFallback.hidden = true;
                };
                docPreviewFrame.style.zIndex = '1';
                docPreviewFrame.src = previewObjectUrl;
                docPreviewFallback.hidden = true;
            } else {
                docPreviewFallback.innerHTML = `
                    <strong>Preview indisponível</strong>
                    <p>O arquivo foi carregado, mas não pôde ser renderizado neste navegador.</p>
                `;
                docPreviewFallback.hidden = false;
            }
        } else {
            docPreviewFallback.innerHTML = `
                <strong>Preview indisponível</strong>
                <p>Este documento não possui arquivo para exibição.</p>
            `;
            docPreviewFallback.hidden = false;
        }
    } catch (error) {
        console.error(error);
        resetPage('Não foi possível carregar o documento selecionado.');
    }
}

backToDocumentsBtn.addEventListener('click', () => {
    window.location.href = 'censurados.html';
});

openCensoredBtn.addEventListener('click', () => {
    window.location.href = `censurados.html?doc_id=${docId}`;
});

startRedactionBtn.addEventListener('click', async () => {
    const token = localStorage.getItem('token');
    if (!token) {
        window.location.href = '../auth/login.html';
        return;
    }

    if (!podeBaixarAgora()) {
        avisar('Acesso à descensura indisponível. Confira as permissões e a aprovação.');
        return;
    }

    try {
        downloadBusy = true;
        atualizarBotao();
        const rota = approvalMode === 'exigida' ? versaoAtual() : 'parcial';
        const response = await fetch(`${API_ROOT}/documentos/${docId}/${rota}`, {
            headers: {
                Authorization: `Bearer ${token}`,
            },
        });

        if ([403, 404, 409, 503].includes(response.status)) {
            avisar(textoErro(response.status));
            await carregarAprovacao();
            return;
        }

        if (response.status === 401) {
            logoutExpired();
            return;
        }

        if (!response.ok) {
            throw new Error('Falha ao baixar o documento.');
        }

        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = `${docTitle.textContent}_descensurado.pdf`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
    } catch (error) {
        console.error(error);
        avisar('Não foi possível baixar a descensura do documento.');
    } finally {
        downloadBusy = false;
        atualizarBotao();
    }
});

window.addEventListener('beforeunload', clearPreviewUrl);

loadDocument();
