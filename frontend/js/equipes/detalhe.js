const userNameElement = document.getElementById('userName');
const userIcon = document.getElementById('userIcon');

const teamNameHeader = document.getElementById('teamNameHeader');
const teamSubtitle = document.getElementById('teamSubtitle');
const detailTeamName = document.getElementById('detailTeamName');
const detailTeamDescription = document.getElementById('detailTeamDescription');
const detailCreatedAt = document.getElementById('detailCreatedAt');
const detailTotalMembers = document.getElementById('detailTotalMembers');
const detailTotalDocs = document.getElementById('detailTotalDocs');
const detailMemberList = document.getElementById('detailMemberList');
const detailDocumentList = document.getElementById('detailDocumentList');
const teamDocsCount = document.getElementById('teamDocsCount');
const teamUploadLink = document.getElementById('teamUploadLink');
const memberAddForm = document.getElementById('memberAddForm');
const memberEmailInput = document.getElementById('memberEmailInput');
const memberAddButton = document.getElementById('memberAddButton');
const memberFeedback = document.getElementById('memberFeedback');
const inviteForm = document.getElementById('inviteForm');
const inviteEmail = document.getElementById('inviteEmail');
const inviteButton = document.getElementById('inviteButton');
const inviteOutput = document.getElementById('inviteOutput');
const inviteToken = document.getElementById('inviteToken');
const inviteFeedback = document.getElementById('inviteFeedback');
const policyPanel = document.getElementById('policyPanel');
const policyForm = document.getElementById('policyForm');
const policyRows = document.getElementById('policyRows');
const policyFeedback = document.getElementById('policyFeedback');
const policySaveButton = document.getElementById('policySaveButton');

const API_BASE = `${API_ROOT}/equipes`;
const storedName = localStorage.getItem('userName') || 'Usuario';
function escapeHtml(value) {
    return String(value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/\"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function roleLabel(role) {
    if (!role) {
        return { label: 'Sem cargo', css: 'wait' };
    }

    if (role.toLowerCase() === 'lider') {
        return { label: 'Lider', css: 'ok' };
    }

    return { label: role, css: 'wait' };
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

function documentAccessLabel(canAccess) {
    return canAccess
        ? { label: 'Com acesso', css: 'ok', action: 'Descensurar' }
        : { label: 'Sem acesso', css: 'alert', action: 'Bloqueado' };
}

function openDocumentRedaction(docId) {
    window.location.href = `../documentos/descensura.html?doc_id=${docId}`;
}

function getTeamId() {
    const params = new URLSearchParams(window.location.search);
    const teamId = Number(params.get('team_id'));
    return Number.isFinite(teamId) ? teamId : null;
}

function limparConvite() {
    inviteToken.value = '';
    inviteOutput.hidden = true;
}

function renderTeam(team) {
    limparConvite();
    if (!team) {
        inviteForm.hidden = true;
        teamNameHeader.textContent = 'Equipe nao encontrada';
        teamSubtitle.textContent = 'Nao foi possivel carregar a equipe solicitada';
        detailTeamName.textContent = 'Equipe nao encontrada';
        detailTeamDescription.textContent = 'Verifique se voce tem acesso a esta equipe.';
        detailCreatedAt.textContent = '-';
        detailTotalMembers.textContent = '0';
        detailTotalDocs.textContent = '0';
        detailMemberList.innerHTML = `
            <li class="empty-state">
                <strong>Sem membros</strong>
                <span>A equipe nao pode ser exibida.</span>
            </li>
        `;
        detailDocumentList.innerHTML = `
            <li class="empty-state">
                <strong>Sem documentos</strong>
                <span>Os documentos desta equipe nao puderam ser exibidos.</span>
            </li>
        `;
        teamDocsCount.textContent = '0 documentos';
        return;
    }

    teamNameHeader.textContent = team.nome;
    memberAddForm.hidden = !team.pode_gerenciar_membros;
    inviteForm.hidden = !(team.convites_habilitados && team.pode_gerenciar_membros);
    // Abre o upload com esta equipe ja marcada.
    teamUploadLink.href = `../documentos/censurar.html?equipe=${encodeURIComponent(team.team_id)}`;
    teamUploadLink.hidden = false;
    teamSubtitle.textContent = `${team.membros} membro(s) · ${team.documentos} documento(s)`;
    detailTeamName.textContent = team.nome;
    detailTeamDescription.textContent = team.descricao || 'Sem descricao cadastrada.';
    detailCreatedAt.textContent = formatDate(team.criado_em);
    detailTotalMembers.textContent = team.membros ?? 0;
    detailTotalDocs.textContent = team.documentos ?? 0;

    const members = (team.membros_lista || []).slice().sort((a, b) => {
        const cargoDiff = (b.cargo_nivel || 0) - (a.cargo_nivel || 0);
        if (cargoDiff !== 0) {
            return cargoDiff;
        }
        return String(a.nome || '').localeCompare(String(b.nome || ''), 'pt-BR');
    });

    if (!members.length) {
        detailMemberList.innerHTML = `
            <li class="empty-state">
                <strong>Nenhum membro encontrado</strong>
                <span>Essa equipe ainda nao possui integrantes vinculados.</span>
            </li>
        `;
    } else {
        const podeGerenciar = Boolean(team.pode_gerenciar_membros);
        detailMemberList.innerHTML = members
            .map((member) => {
                const role = roleLabel(member.cargo_nome);
                // Lider ve um seletor no lugar do rotulo; a API confere de novo.
                const cargoMarkup = podeGerenciar
                    ? `<select class="member-role-select" data-cargo-member="${escapeHtml(member.user_id)}" data-cargo-atual="${escapeHtml(member.cargo_nome)}" aria-label="Cargo de ${escapeHtml(member.nome)}">
                        ${(team.cargos || []).map((cargo) => `<option value="${escapeHtml(cargo.nome)}" ${cargo.nome === member.cargo_nome ? 'selected' : ''}>${escapeHtml(roleLabel(cargo.nome).label)}</option>`).join('')}
                       </select>`
                    : `<span class="pill ${role.css} member-role">${escapeHtml(role.label)}</span>`;
                const remover = podeGerenciar
                    ? `<button type="button" class="ghost-button member-remove" data-remove-member="${escapeHtml(member.user_id)}" data-member-name="${escapeHtml(member.nome)}">Remover</button>`
                    : '';
                return `
                    <li>
                        <div class="member-body">
                            <strong>${escapeHtml(member.nome)}</strong>
                            <p class="member-email">${escapeHtml(member.email)}</p>
                            <p>${escapeHtml(role.label)}</p>
                        </div>
                        ${cargoMarkup}
                        ${remover}
                    </li>
                `;
            })
            .join('');
    }

    const documentos = Array.isArray(team.documentos_lista) ? team.documentos_lista : [];
    teamDocsCount.textContent = `${documentos.length} documento(s)`;

    if (!documentos.length) {
        detailDocumentList.innerHTML = `
            <li class="empty-state">
                <strong>Nenhum documento encontrado</strong>
                <span>Esta equipe ainda nao possui documentos cadastrados.</span>
            </li>
        `;
        return;
    }

    detailDocumentList.innerHTML = documentos
        .map((documento) => {
            const access = documentAccessLabel(Boolean(documento.tem_acesso));
            const docClasses = `team-doc-item ${documento.tem_acesso ? 'allowed' : 'denied'}`;
            const actionMarkup = documento.tem_acesso
                ? `<button type="button" class="team-doc-action" data-doc-redaction="${documento.doc_id}">${access.action}</button>`
                : `<button type="button" class="team-doc-action disabled" disabled>${access.action}</button>`;

            return `
                <li class="${docClasses}">
                    <div class="team-doc-top">
                        <div>
                            <strong>${escapeHtml(documento.nome_original)}</strong>
                            <p>${escapeHtml(documento.autor_nome || 'Autor desconhecido')} · ${escapeHtml(formatDate(documento.criado_em))}</p>
                        </div>
                        <span class="pill ${access.css}">${escapeHtml(access.label)}</span>
                    </div>

                    <div class="team-doc-meta">
                        <span class="pill wait">Extensao ${escapeHtml(documento.extensao || '-')}</span>
                        <span class="pill wait">${escapeHtml(formatBytes(documento.tamanho_bytes))}</span>
                        <span class="pill wait">Nivel ${escapeHtml(String(documento.nivel_seguranca ?? '-'))}</span>
                    </div>

                    <div class="team-doc-footer">
                        <span>${escapeHtml(documento.status_processamento || 'status indisponivel')}</span>
                        ${actionMarkup}
                    </div>
                </li>
            `;
        })
        .join('');
}

detailDocumentList.addEventListener('click', (event) => {
    const target = event.target.closest('[data-doc-redaction]');
    if (target) {
        openDocumentRedaction(target.dataset.docRedaction);
        return;
    }

    const docCard = event.target.closest('.team-doc-item');
    if (!docCard) {
        return;
    }

    const docId = docCard.querySelector('[data-doc-redaction]')?.dataset.docRedaction || null;
    const isAllowed = docCard.classList.contains('allowed');

    if (!isAllowed) {
        avisar('Você não tem permissão para descensurar este documento.');
        return;
    }

    if (docId) {
        openDocumentRedaction(docId);
    }
});

// ------------------------------------------------------- gestao de membros

function showMemberFeedback(message, erro = false) {
    memberFeedback.textContent = message;
    memberFeedback.classList.toggle('erro', erro);
    memberFeedback.hidden = !message;
}

async function chamarMembros(caminho, opcoes) {
    const response = await fetch(`${API_BASE}/${getTeamId()}/membros${caminho}`, {
        ...opcoes,
        headers: {
            Authorization: `Bearer ${localStorage.getItem('token')}`,
            'Content-Type': 'application/json',
        },
    });
    if (response.status === 401) {
        localStorage.removeItem('token');
        window.location.href = '../auth/login.html';
        return null;
    }
    const corpo = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(typeof corpo.detail === 'string' ? corpo.detail : 'Não foi possível concluir a operação.');
    }
    return corpo;
}

memberAddForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    memberAddButton.disabled = true;
    showMemberFeedback('');
    try {
        const resultado = await chamarMembros('', {
            method: 'POST',
            body: JSON.stringify({ email: memberEmailInput.value.trim() }),
        });
        if (resultado) {
            memberEmailInput.value = '';
            renderTeam(resultado.equipe);
            showMemberFeedback(resultado.mensagem);
        }
    } catch (error) {
        showMemberFeedback(error.message, true);
    } finally {
        memberAddButton.disabled = false;
    }
});

document.getElementById('inviteClear').addEventListener('click', limparConvite);
inviteForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    limparConvite();
    inviteButton.disabled = true;
    inviteFeedback.hidden = true;
    try {
        const response = await fetch(`${API_BASE}/${getTeamId()}/convites`, {
            method: 'POST',
            headers: { Authorization: `Bearer ${localStorage.getItem('token')}`, 'Content-Type': 'application/json' },
            body: JSON.stringify({ email: inviteEmail.value.trim() }),
        });
        if (response.status === 401) {
            localStorage.removeItem('token');
            window.location.href = '../auth/login.html';
            return;
        }
        const dados = await response.json().catch(() => ({}));
        if (!response.ok || !dados.convite) {
            throw new Error(typeof dados.detail === 'string' ? dados.detail : 'Não foi possível gerar o convite.');
        }
        // Apenas temporariamente na caixa: nunca na URL, log ou storage.
        inviteToken.value = dados.convite;
        inviteOutput.hidden = false;
        inviteToken.select();
        inviteEmail.value = '';
    } catch (error) {
        inviteFeedback.textContent = error.message;
        inviteFeedback.classList.add('erro');
        inviteFeedback.hidden = false;
    } finally {
        inviteButton.disabled = false;
    }
});

detailMemberList.addEventListener('click', async (event) => {
    const botao = event.target.closest('[data-remove-member]');
    if (!botao) {
        return;
    }
    const confirmado = await confirmar({
        titulo: `Remover ${botao.dataset.memberName} da equipe?`,
        mensagem: 'A pessoa deixa de ver os documentos desta equipe. A remoção fica registrada na auditoria.',
        confirmar: 'Remover',
        perigo: true,
    });
    if (!confirmado) {
        return;
    }
    botao.disabled = true;
    showMemberFeedback('');
    try {
        const resultado = await chamarMembros(`/${encodeURIComponent(botao.dataset.removeMember)}`, { method: 'DELETE' });
        if (resultado) {
            renderTeam(resultado.equipe);
            showMemberFeedback(resultado.mensagem);
        }
    } catch (error) {
        botao.disabled = false;
        showMemberFeedback(error.message, true);
    }
});

detailMemberList.addEventListener('change', async (event) => {
    const seletor = event.target.closest('[data-cargo-member]');
    if (!seletor) {
        return;
    }
    seletor.disabled = true;
    showMemberFeedback('');
    try {
        const resultado = await chamarMembros(`/${encodeURIComponent(seletor.dataset.cargoMember)}`, {
            method: 'PATCH',
            body: JSON.stringify({ cargo: seletor.value }),
        });
        if (resultado) {
            renderTeam(resultado.equipe);
            showMemberFeedback(resultado.mensagem);
        }
    } catch (error) {
        // Volta o seletor ao cargo que ainda vale.
        seletor.value = seletor.dataset.cargoAtual;
        seletor.disabled = false;
        showMemberFeedback(error.message, true);
    }
});

// ------------------------------------------------------- politica de niveis

const ROTULO_NIVEL = {
    1: 'Nível 1 · todos os membros',
    2: 'Nível 2 · supervisor e líder',
    3: 'Nível 3 · só o líder',
};

function avisoPolitica(mensagem, erro = false) {
    policyFeedback.textContent = mensagem;
    policyFeedback.classList.toggle('erro', erro);
    policyFeedback.hidden = !mensagem;
}

async function chamarPolitica(opcoes) {
    const response = await fetch(`${API_BASE}/${getTeamId()}/politica-niveis`, {
        ...opcoes,
        headers: {
            Authorization: `Bearer ${localStorage.getItem('token')}`,
            'Content-Type': 'application/json',
        },
    });
    const corpo = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(typeof corpo.detail === 'string' ? corpo.detail : 'Não foi possível carregar a política.');
    }
    return corpo;
}

function renderPolitica(politica) {
    const podeEditar = Boolean(politica.pode_editar);
    policySaveButton.hidden = !podeEditar;
    policyRows.innerHTML = (politica.tipos || [])
        .map((linha) => {
            const nivel = podeEditar
                ? `<label class="sr-only" for="nivel-${escapeHtml(linha.tipo)}">Nível exigido para ${escapeHtml(linha.rotulo)}</label>
                   <select class="member-role-select policy-select" id="nivel-${escapeHtml(linha.tipo)}" data-tipo="${escapeHtml(linha.tipo)}">
                       ${[1, 2, 3].map((n) => `<option value="${n}" ${n === linha.nivel ? 'selected' : ''}>${ROTULO_NIVEL[n]}</option>`).join('')}
                   </select>`
                : escapeHtml(ROTULO_NIVEL[linha.nivel] || String(linha.nivel));
            const situacao = linha.nivel === linha.padrao ? 'padrão' : `ajustado (padrão: nível ${linha.padrao})`;
            return `
                <tr>
                    <th scope="row">${escapeHtml(linha.rotulo)}</th>
                    <td>${nivel}</td>
                    <td>${escapeHtml(situacao)}</td>
                </tr>`;
        })
        .join('');
    policyPanel.hidden = false;
}

async function carregarPolitica() {
    try {
        renderPolitica(await chamarPolitica({ method: 'GET' }));
    } catch (error) {
        console.error(error);
    }
}

policyForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    const niveis = {};
    policyRows.querySelectorAll('.policy-select').forEach((seletor) => {
        niveis[seletor.dataset.tipo] = Number(seletor.value);
    });
    policySaveButton.disabled = true;
    avisoPolitica('');
    try {
        const resultado = await chamarPolitica({ method: 'PUT', body: JSON.stringify({ niveis }) });
        renderPolitica(resultado.politica);
        avisoPolitica(resultado.mensagem);
    } catch (error) {
        avisoPolitica(error.message, true);
    } finally {
        policySaveButton.disabled = false;
    }
});

async function loadTeam() {
    const token = localStorage.getItem('token');
    if (!token) {
        window.location.href = '../auth/login.html';
        return;
    }

    const teamId = getTeamId();
    if (!teamId) {
        renderTeam(null);
        return;
    }

    try {
        const response = await fetch(`${API_BASE}/${teamId}`, {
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
            throw new Error('Falha ao carregar equipe.');
        }

        const data = await response.json();
        const backendUser = data?.usuario;
        if (backendUser?.nome) {
            localStorage.setItem('userName', backendUser.nome);
            localStorage.setItem('userId', String(backendUser.user_id));
            userNameElement.textContent = backendUser.nome;
            userIcon.textContent = backendUser.nome.charAt(0).toUpperCase();
        }

        renderTeam(data);
        carregarPolitica();
    } catch (error) {
        console.error(error);
        renderTeam(null);
    }
}

loadTeam();
