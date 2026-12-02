const goToUploadBtn = document.getElementById('goToUploadBtn');
const docsList = document.getElementById('docsList');
const docsEmptyState = document.getElementById('docsEmptyState');
const docsCountPill = document.getElementById('docsCountPill');
const currentUserLabel = document.getElementById('currentUserLabel');
const detailEmptyState = document.getElementById('detailEmptyState');
const detailShell = document.getElementById('detailShell');
const detailTitle = document.getElementById('detailTitle');
const detailTeam = document.getElementById('detailTeam');
const detailDate = document.getElementById('detailDate');
const detailSecurity = document.getElementById('detailSecurity');
const detailOriginal = document.getElementById('detailOriginal');
const detailPreviewFrame = document.getElementById('detailPreviewFrame');
const detailPreviewFallback = document.getElementById('detailPreviewFallback');
const undoRedactionBtn = document.getElementById('undoRedactionBtn');
const closeDetailsBtn = document.getElementById('closeDetailsBtn');
const deleteDocBtn = document.getElementById('deleteDocBtn');
const receiptBtn = document.getElementById('receiptBtn');
const pageFeedback = document.getElementById('pageFeedback');
const loadingStep = document.getElementById('loadingStep');
const loadingStepLabel = document.getElementById('loadingStepLabel');
const loadingFileName = document.getElementById('loadingFileName');
const loadingBadgeRedaction = document.getElementById('loadingBadgeRedaction');
const loadingBadgeTeams = document.getElementById('loadingBadgeTeams');

const API_DOCUMENTS = `${API_ROOT}/documentos/censurados`;
const initialDocId = Number(new URLSearchParams(window.location.search).get('doc_id'));

const storedName = localStorage.getItem('userName') || 'Usuario';currentUserLabel.textContent = storedName;

const state = {
    documentos: [],
    selectedDoc: null,
    previewObjectUrl: null,
    loadingTimeoutId: null,
};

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
        return 'data indisponivel';
    }

    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
        return 'data invalida';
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

function toggleDetailState(hasDocument) {
    detailEmptyState.hidden = hasDocument;
    detailShell.hidden = !hasDocument;
}

function clearPreviewUrl() {
    if (state.previewObjectUrl) {
        URL.revokeObjectURL(state.previewObjectUrl);
        state.previewObjectUrl = null;
    }
}

function renderDocumentsList() {
    docsCountPill.textContent = `${state.documentos.length} documento(s)`;

    if (!state.documentos.length) {
        docsEmptyState.innerHTML = `
            <strong>Nenhum documento encontrado</strong>
            <span>Você ainda não possui documentos censurados vinculados ao seu usuário.</span>
        `;
        docsList.innerHTML = '';
        toggleDetailState(false);
        return;
    }

    docsEmptyState.hidden = true;
    docsList.innerHTML = state.documentos
        .map((documento) => `
            <article class="doc-card ${state.selectedDoc && state.selectedDoc.doc_id === documento.doc_id ? 'active' : ''}" data-doc-id="${documento.doc_id}">
                <div class="doc-card-top">
                    <div>
                        <strong>${escapeHtml(documento.nome_original)}</strong>
                        <p>${escapeHtml(formatDate(documento.criado_em))}</p>
                    </div>
                    <span class="doc-tag">${escapeHtml(securityLabel(documento.nivel_seguranca))}</span>
                </div>
                <div class="doc-card-meta">
                    <span class="doc-tag">Equipe: ${escapeHtml(documento.equipe_nome || 'Sem equipe')}</span>
                    <span class="doc-tag">Tamanho: ${escapeHtml(formatBytes(documento.tamanho_bytes))}</span>
                </div>
                <div class="doc-actions">
                    <button type="button" class="cta-censor" data-action="redact" data-doc-id="${documento.doc_id}">Ver Arquivo Original</button>
                    <button type="button" class="ghost-button" data-action="details" data-doc-id="${documento.doc_id}">Detalhes</button>
                </div>
            </article>
        `)
        .join('');
}

function renderDocumentDetails(documento) {
    if (!documento) {
        clearPreviewUrl();
        detailPreviewFrame.src = 'about:blank';
        detailPreviewFallback.hidden = false;
        detailPreviewFallback.innerHTML = `
            <strong>Selecione um documento</strong>
            <p>Escolha um item na lista para ver a preview do documento censurado e como o original está guardado.</p>
        `;
        toggleDetailState(false);
        return;
    }

    state.selectedDoc = documento;
    detailTitle.textContent = documento.nome_original || '-';
    detailTeam.textContent = documento.equipe_nome || '-';
    detailDate.textContent = formatDate(documento.criado_em);
    detailSecurity.textContent = securityLabel(documento.nivel_seguranca);
    // O campo chave_criptografica nao cifra nada (PI-III #146): a tela mostra
    // como o original esta guardado de fato.
    detailOriginal.textContent = 'Guardado no servidor, aberto só pelo cargo';
    // Exclusao: so o lider da equipe dona; a API decide e devolve pode_excluir.
    deleteDocBtn.hidden = !documento.pode_excluir;
    deleteDocBtn.disabled = documento.modo_exclusao === 'indisponivel';
    deleteDocBtn.textContent = documento.modo_exclusao === 'lixeira' ? 'Mover para lixeira' : 'Excluir documento';

    clearPreviewUrl();
    detailPreviewFallback.hidden = false;
    detailPreviewFallback.innerHTML = `
        <strong>Carregando preview</strong>
        <p>Buscando o arquivo protegido para exibir o documento completo.</p>
    `;
    detailPreviewFrame.src = 'about:blank';
    detailPreviewFrame.onload = null;

    if (documento.preview_url) {
        const token = localStorage.getItem('token');
        if (token) {
            fetch(`${API_ROOT}${documento.preview_url}`, {
                headers: {
                    Authorization: `Bearer ${token}`,
                },
            })
                .then((response) => {
                    if (!response.ok) {
                        throw new Error('Falha ao carregar preview.');
                    }

                    return response.blob();
                })
                .then((blob) => {
                    state.previewObjectUrl = URL.createObjectURL(blob);
                    detailPreviewFrame.onload = () => {
                        detailPreviewFallback.hidden = true;
                    };
                    detailPreviewFrame.style.zIndex = '1';
                    detailPreviewFrame.src = state.previewObjectUrl;
                    detailPreviewFallback.hidden = true;
                })
                .catch((error) => {
                    console.error(error);
                    detailPreviewFallback.innerHTML = `
                        <strong>Preview indisponível</strong>
                        <p>O arquivo existe, mas não pôde ser renderizado no navegador. Os metadados do documento continuam disponíveis ao lado.</p>
                    `;
                    detailPreviewFallback.hidden = false;
                });
        }
    } else {
        detailPreviewFallback.innerHTML = `
            <strong>Preview indisponível</strong>
            <p>Este documento não possui arquivo para exibição.</p>
        `;
        detailPreviewFallback.hidden = false;
    }

    toggleDetailState(true);
    renderDocumentsList();
}

async function loadDocumentDetails(docId) {
    const token = localStorage.getItem('token');
    if (!token) {
        window.location.href = '../auth/login.html';
        return;
    }

    const response = await fetch(`${API_DOCUMENTS}/${docId}`, {
        headers: {
            Authorization: `Bearer ${token}`,
        },
    });

    if (response.status === 401) {
        localStorage.removeItem('token');
        window.location.href = '../auth/login.html';
        return;
    }

    if (!response.ok) {
        throw new Error('Falha ao carregar detalhes do documento.');
    }

    return response.json();
}

async function loadDocuments() {
    const token = localStorage.getItem('token');
    if (!token) {
        window.location.href = '../auth/login.html';
        return;
    }

    try {
        const response = await fetch(API_DOCUMENTS, {
            headers: {
                Authorization: `Bearer ${token}`,
            },
        });

        if (response.status === 401) {
            localStorage.removeItem('token');
            window.location.href = '../auth/login.html';
            return;
        }

        if (!response.ok) {
            throw new Error('Falha ao carregar documentos censurados.');
        }

        const data = await response.json();
        state.documentos = Array.isArray(data.documentos) ? data.documentos : [];
        docsCountPill.textContent = `${data.total || state.documentos.length} documento(s)`;
        currentUserLabel.textContent = `#${data.usuario?.user_id || '-'} ${data.usuario?.nome || storedName}`;
        renderDocumentsList();

        if (state.documentos.length) {
            const initialDocument = state.documentos.find((documento) => Number(documento.doc_id) === initialDocId) || state.documentos[0];
            const detalheInicial = await loadDocumentDetails(initialDocument.doc_id);
            renderDocumentDetails(detalheInicial);
        }
    } catch (error) {
        console.error(error);
        docsEmptyState.innerHTML = `
            <strong>Erro ao carregar documentos</strong>
            <span>Verifique se o backend está ativo e se sua sessão continua válida.</span>
        `;
        docsList.innerHTML = '';
        toggleDetailState(false);
    }
}

goToUploadBtn.addEventListener('click', () => {
    window.location.href = 'censurar.html';
});

docsList.addEventListener('click', (event) => {
    const redactionButton = event.target.closest('[data-action="redact"]');
    if (redactionButton) {
        const docId = Number(redactionButton.dataset.docId);
        window.location.href = `descensura.html?doc_id=${docId}`;
        return;
    }

    const button = event.target.closest('[data-action="details"]');
    if (!button) {
        return;
    }

    const docId = Number(button.dataset.docId);
    const selected = state.documentos.find((documento) => Number(documento.doc_id) === docId);
    if (selected) {
        loadDocumentDetails(docId)
            .then(renderDocumentDetails)
            .catch((error) => {
                console.error(error);
                avisar('Não foi possível carregar os detalhes do documento.');
            });
    }
});

undoRedactionBtn.addEventListener('click', () => {
    if (!state.selectedDoc) {
        avisar('Selecione um documento para descensurar.', 'info');
        return;
    }
    window.location.href = `descensura.html?doc_id=${state.selectedDoc.doc_id}`;
});

closeDetailsBtn.addEventListener('click', () => {
    clearPreviewUrl();
    detailPreviewFrame.onload = null;
    toggleDetailState(false);
    state.selectedDoc = null;
    renderDocumentsList();
});

function mostrarAviso(mensagem, erro = false) {
    pageFeedback.textContent = mensagem;
    pageFeedback.classList.toggle('erro', erro);
    pageFeedback.hidden = false;
    pageFeedback.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

async function excluirDocumento(documento) {
    const lixeira = documento.modo_exclusao === 'lixeira';
    if (!['lixeira', 'definitivo'].includes(documento.modo_exclusao)) {
        mostrarAviso('Política de exclusão indisponível. Reabra os detalhes.', true);
        return;
    }
    const confirmado = await confirmar({
        titulo: lixeira ? `Mover "${documento.nome_original}" para a lixeira?` : `Excluir "${documento.nome_original}"?`,
        mensagem: lixeira
            ? 'O documento deixará de aparecer nas listas e downloads desta equipe. Um líder poderá restaurá-lo até o prazo de retenção. Depois, a restauração ficará indisponível. Nenhuma remoção automática está ativa.'
            : 'O documento, os dados sensíveis detectados e os arquivos serão removidos definitivamente desta equipe. Cópias de outras equipes são preservadas. A ação não pode ser desfeita.',
        confirmar: lixeira ? 'Mover para lixeira' : 'Excluir documento',
        cancelar: 'Cancelar',
        perigo: true,
    });
    if (!confirmado) {
        return;
    }

    const token = localStorage.getItem('token');
    deleteDocBtn.disabled = true;
    try {
        const response = await fetch(`${API_ROOT}/documentos/${documento.doc_id}?modo_esperado=${documento.modo_exclusao}`, {
            method: 'DELETE',
            headers: { Authorization: `Bearer ${token}` },
        });
        if (response.status === 401) {
            localStorage.removeItem('token');
            window.location.href = '../auth/login.html';
            return;
        }
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(data.detail || 'Não foi possível excluir o documento.');
        }

        clearPreviewUrl();
        state.selectedDoc = null;
        toggleDetailState(false);
        await loadDocuments();
        await carregarLixeira();
        mostrarAviso(data.modo === 'lixeira'
            ? `Documento movido para a lixeira. Prazo: ${formatDate(data.expurgo_em)}.`
            : (data.falhas_arquivos ? 'Registro excluído; a remoção de arquivos precisa de revisão.' : `Documento "${documento.nome_original}" excluído.`));
    } catch (error) {
        console.error(error);
        mostrarAviso(error.message, true);
    } finally {
        deleteDocBtn.disabled = false;
    }
}

deleteDocBtn.addEventListener('click', () => {
    if (state.selectedDoc) {
        excluirDocumento(state.selectedDoc);
    }
});

const trashPanel = document.getElementById('trashPanel');
const trashList = document.getElementById('trashList');
const trashEmpty = document.getElementById('trashEmpty');

async function carregarLixeira() {
    try {
        const response = await fetch(`${API_ROOT}/documentos/lixeira`, {
            headers: { Authorization: `Bearer ${localStorage.getItem('token')}` },
        });
        if (!response.ok) throw new Error('Não foi possível consultar a lixeira.');
        const data = await response.json();
        trashPanel.hidden = !data.disponivel;
        trashList.replaceChildren();
        trashEmpty.textContent = data.total ? '' : 'Nenhum documento na lixeira.';
        for (const item of data.documentos) {
            const artigo = document.createElement('article');
            artigo.className = 'detail-card';
            const nome = document.createElement('strong');
            nome.textContent = item.nome_original;
            const prazo = document.createElement('p');
            prazo.textContent = `${item.equipe_nome} — Prazo: ${formatDate(item.expurgo_em)}`;
            artigo.append(nome, prazo);
            if (item.pode_restaurar) {
                const restaurar = document.createElement('button');
                restaurar.type = 'button';
                restaurar.className = 'ghost-button';
                restaurar.textContent = 'Restaurar';
                restaurar.addEventListener('click', () => restaurarDaLixeira(item, restaurar));
                artigo.append(restaurar);
            } else {
                const vencido = document.createElement('p');
                vencido.textContent = 'Restauração indisponível';
                artigo.append(vencido);
            }
            trashList.append(artigo);
        }
    } catch (error) {
        trashList.replaceChildren();
        trashEmpty.textContent = 'Não foi possível consultar a lixeira.';
    }
}

async function restaurarDaLixeira(item, botao) {
    const autorizado = await confirmar({
        titulo: 'Restaurar documento?', mensagem: 'O documento voltará às listas da equipe e aos acessos autorizados.',
        confirmar: 'Restaurar', cancelar: 'Cancelar',
    });
    if (!autorizado) return;
    botao.disabled = true;
    try {
        const response = await fetch(`${API_ROOT}/documentos/${item.doc_id}/restaurar`, {
            method: 'POST', headers: { Authorization: `Bearer ${localStorage.getItem('token')}` },
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || 'Não foi possível restaurar o documento.');
        await loadDocuments();
        await carregarLixeira();
        mostrarAviso('Documento restaurado.');
    } catch (error) {
        mostrarAviso(error.message, true);
    } finally {
        botao.disabled = false;
    }
}

document.getElementById('trashRefreshBtn').addEventListener('click', carregarLixeira);
carregarLixeira();
window.addEventListener('beforeunload', clearPreviewUrl);

loadDocuments();

// Comprovante de anonimizacao: PDF gerado pela API, sem dado pessoal.
receiptBtn.addEventListener('click', async () => {
    if (!state.selectedDoc) {
        avisar('Selecione um documento.', 'info');
        return;
    }
    const documento = state.selectedDoc;
    receiptBtn.disabled = true;
    try {
        const response = await fetch(`${API_ROOT}/documentos/${documento.doc_id}/comprovante`, {
            headers: { Authorization: `Bearer ${localStorage.getItem('token')}` },
        });
        if (response.status === 401) {
            localStorage.removeItem('token');
            window.location.href = '../auth/login.html';
            return;
        }
        if (!response.ok) {
            const corpo = await response.json().catch(() => ({}));
            throw new Error(corpo.detail || 'Não foi possível gerar o comprovante.');
        }
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.href = url;
        link.download = `${documento.nome_original}_comprovante.pdf`;
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
        avisar('Comprovante baixado.', 'sucesso');
    } catch (error) {
        console.error(error);
        avisar(error.message);
    } finally {
        receiptBtn.disabled = false;
    }
});
