# Análise da hierarquia de usuários, perfis e permissões (#122)

**Referência:** main `4f50bd1`, 01/12/2026.
**Status:** levantamento do comportamento atual e proposta. Nenhuma regra de
acesso foi modificada. Não confundir com implementação do administrador (#285).

## 1. Estrutura atual

```text
Organização (limite de isolamento)
├── Usuários (uma organização por usuário)
└── Equipes (uma organização por equipe)
    └── Vínculos usuario_equipe (usuário + equipe + cargo)
        └── Documentos e níveis de segurança
```

A identidade é autenticada por login e JWT. A tabela `cargo` contém o catálogo
de níveis, mas a autorização de um documento depende do vínculo na equipe dele,
não necessariamente do maior nível do usuário em todas as equipes. O mesmo
usuário pode ser líder na equipe A e membro na B. A identidade exibida pode
usar o maior cargo da organização, mas não se deve empregá-lo como autorização
universal sobre documentos.

O código de entrada é `backend/app/routes/auth.py` (`cadastrar`, `identidade`,
`cargo_efetivo`); o cadastro público atualmente cria uma organização e uma equipe
próprias e atribui o cargo líder ao novo usuário. O seed de demonstração cria
três contas fictícias numa mesma organização para ensaiar o fluxo.

## 2. Responsabilidades existentes

| Operação (dentro da equipe, salvo indicação) | Membro (1) | Supervisor (2) | Líder (3) |
| --- | --- | --- | --- |
| Listar, detalhar e abrir censurado da própria equipe | Sim | Sim | Sim |
| Pedir parcial | Depende do nível do documento | Depende do nível do documento | Sim |
| Abrir original (configuração padrão) | Não | Não | Sim |
| Excluir documento | Não | Não | Sim |
| Consultar política de tipos de dados | Sim | Sim | Sim |
| Alterar política | Não | Não | Sim |
| Consultar auditoria da equipe | Não | Sim | Sim |
| Adicionar/remover membro ou alterar cargo | Não | Não | Sim |
| Criar equipe | Não, se não tiver cargo de gestão em outra equipe | Sim | Sim |

A criação exige cargo de supervisor/líder em alguma equipe da organização; quem
cria vira líder da nova equipe. No código atual, a rota de adicionar membro
exige líder, apesar da descrição legada do supervisor na tabela cargo. Usuário
de outra organização ou fora da equipe não deve descobrir a existência de
documentos; rotas documentais respondem 404, inclusive para outro time da mesma
organização. A tentativa dentro da equipe sem nível suficiente responde 403.

Os níveis mínimos de parcial/original combinam cargo e nível de segurança
escolhido no upload. Com `SAFEMASK_NIVEL_MIN_DESCENSURA=3` (padrão):

| Nível do documento | Menor cargo para parcial | Menor cargo para original |
| --- | --- | --- |
| 1 — Básico | Membro | Líder |
| 2 — Proteção média | Supervisor | Líder |
| 3 — Proteção alta | Supervisor | Líder |
| 4 — Proteção máxima | Líder | Líder |

A parcial cobre os dados cujo nível requerido ultrapassa o cargo. Quando o
usuário alcança o mínimo do original, a rota parcial também pode entregar o
original. Uma redução do limiar de descensura não reduz o mínimo abaixo do
nível documental. A matriz completa está em
[matriz de acesso](matriz-de-acesso.md).

## 3. Modelo recomendado para uma instalação empresarial

| Papel proposto | Responsabilidade e limite |
| --- | --- |
| Administrador da instalação | Bootstrap da organização única, provisionar/recuperar contas e atribuir vínculos autorizados; não implicar automaticamente direito de leitura do original de todas as equipes |
| Líder de equipe | Gerenciar equipe, cargos, política, documentos e acessos conforme matriz |
| Supervisor | Acompanhar equipe, consultar auditoria e acessar versões autorizadas |
| Membro | Operar documentos da equipe, menor privilégio, acesso conforme nível |

**Proposta, não comportamento implementado:** bootstrap inicial controlado
(sem senha fixa), impedir criação de uma organização por novo empregado;
provisionamento autenticado para vincular membros à organização única.
Manter separação por equipe mesmo em uma única instalação. Não eliminar filtros
de organização até haver migração segura e testes de isolamento.

Regras recomendadas: menor privilégio na entrada; contas individuais; negar
por padrão; backend valida a cada ação; alteração de cargo auditável e efeito
imediato; manter ao menos um líder por equipe; separar administração técnica de
acesso aos documentos. Um membro com documentos não pode ser removido hoje:
seu vínculo é o proprietário no banco e há cascata de exclusão. Recomenda-se
transferência controlada de responsabilidade antes de desligar a pessoa, como
evolução própria, não remover a proteção existente.

## 4. Evidência e lacunas

- `backend/app/core/autorizacao.py` — regras de cargo e nível.
- `backend/app/routes/equipes.py` — criação, gestão e política.
- `backend/app/routes/documentos.py` — autorização e entrega.
- `backend/app/routes/auditoria.py` — consulta por equipe, mínimo supervisor.
- `backend/tests/test_matriz_acesso.py`, `test_autorizacao.py`,
  `test_isolamento_organizacao.py`, `test_membros_equipe.py`,
  `test_alterar_cargo.py` — cobertura existente a executar.
- `backend/tests/test_politica_niveis.py`, `test_auditoria_consulta.py`
  — política e auditoria.

Aceite de #122: revisar este modelo com a equipe, confirmar responsabilidades
do administrador, checar cenários da matriz em laboratório e registrar a
decisão. #285 (bootstrap de administrador e cadastro empresarial) e validação
de mudanças novas não estão concluídas por esta análise.
