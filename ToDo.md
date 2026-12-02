# ToDo — SafeMask

> Lista de próximos passos baseada em [`estrutura_logica.md`](estrutura_logica.md).
> Ordem recomendada: backend primeiro, client depois, testes em cada fase.

---

## Estado atual

- [x] Fases 0, 1, 2, 3 e 4.1 concluídas.
- [x] Modo demonstração no client.
- [x] Redesign do client conforme Figma.
- [x] Cifra do original, métricas e auditoria.
- [x] Documentação de instalação.
- [x] `estrutura_logica.md` criado e planejamento desktop anterior aposentado.
- [ ] Fase 4.2: teste em VM Windows com pasta de rede real e 2 clients.
- [ ] Feature de pastas, ACL, admin global e níveis 4/admin.

---

## Prioridade 1 — Fase 1: modelo e migração

### Models

- [ ] Criar `backend/app/models/pasta.py`.
  - `pasta_id`
  - `organizacao_id`
  - `parent_id`
  - `nome`
  - `caminho_rede`
  - `herda_acl`
  - `criado_em`
- [ ] Criar `backend/app/models/pasta_equipe.py`.
  - `pasta_id`
  - `team_id`
  - `permissao` (`ler`/`gerenciar`)
  - unicidade por `(pasta_id, team_id)`
- [ ] Registrar os novos models em `backend/app/models/__init__.py`.
- [ ] Adicionar em `Documento`:
  - `pasta_id` (FK nullable no primeiro momento)
  - `criado_por_user_id`
  - `equipe_origem_id` (procedência)
- [ ] Adicionar em `Usuario`:
  - `admin_organizacao` (boolean, default `false`)
- [ ] Alterar `PoliticaNivel`:
  - adicionar `pasta_id`
  - manter `team_id` temporariamente para migração
  - criar unicidade por `(pasta_id, tipo_entidade)`

### Migração e seed

- [ ] Criar `garantir_schema_pastas()` em `backend/app/database.py`.
- [ ] Chamar a migração no boot em `backend/app/main.py`.
- [ ] Criar pasta raiz `Documentos da empresa` sem ACL.
- [ ] Criar uma subpasta para cada equipe existente.
- [ ] Compartilhar cada subpasta com a própria equipe.
- [ ] Copiar a política de níveis da equipe para a pasta dela.
- [ ] Mover documentos atuais para a pasta da equipe de origem.
- [ ] Preencher `Documento.pasta_id` e depois tornar obrigatório.
- [ ] Marcar o admin do seed como `admin_organizacao = true`.
- [ ] Manter fallback temporário para documentos sem pasta.
- [ ] Garantir que a migração seja idempotente.

### Testes da Fase 1

- [ ] Testar criação das tabelas em banco novo.
- [ ] Testar migração de banco existente com equipes e documentos.
- [ ] Testar backfill de `pasta_id`.
- [ ] Testar cópia da política de níveis para a pasta.
- [ ] Testar seed com admin global e pasta raiz.
- [ ] Testar que rodar a migração duas vezes não duplica dados.

### Critérios de conclusão

- [ ] Banco novo sobe com as tabelas e a pasta raiz.
- [ ] Banco antigo migra sem perder documentos.
- [ ] Admin do seed tem `admin_organizacao = true`.
- [ ] `pytest` e `ruff` passam.

---

## Prioridade 2 — Fase 2: autorização e níveis

### Helpers de acesso

- [ ] Implementar em `backend/app/core/autorizacao.py`:
  - `acesso_pasta(db, usuario, pasta_id)`
  - `equipes_com_acesso(db, pasta_id)`
  - `pode_gerenciar_pasta(db, usuario, pasta_id)`
  - `nivel_efetivo_documento(db, usuario, documento)`
  - `pode_ver_original(db, usuario)`
- [ ] Calcular ACL efetiva com herança.
- [ ] Respeitar `herda_acl = false`.
- [ ] Calcular cargo efetivo somente entre equipes com acesso à pasta.
- [ ] Admin global ignora ACL e tem nível efetivo 4.
- [ ] Remover `Documento.user_team_id` como fonte de acesso.
- [ ] Manter fallback temporário para documentos legados sem pasta.

### Original e parcial

- [ ] Restringir `/documentos/{id}/original` ao admin global.
- [ ] Remover o atalho que entrega original ao líder em `/parcial`.
- [ ] Garantir que nível 4 nunca seja revelado para não-admin.
- [ ] Atualizar textos e respostas de erro das rotas.
- [ ] Atualizar o client para esconder “Original integral” de não-admin.

### Nível 4

- [ ] Alterar `NIVEL_MAXIMO` para 4.
- [ ] Definir nível 4 para CPF, RG, CNH, CNS, CID-10 e CRM.
- [ ] Ajustar `MAPA_ENTIDADES_NER` e `configuracoes_regex()`.
- [ ] Ajustar validação da política para aceitar 1–4.
- [ ] Impedir líder de rebaixar tipo crítico para 3.
- [ ] Permitir que só admin ajuste nível 4.
- [ ] Atualizar `ROTULOS` e a tela de política.

### Testes da Fase 2

- [ ] Admin vê e baixa original.
- [ ] Líder não baixa original.
- [ ] Líder não vê CPF/RG/CNH/CNS/CID/CRM via parcial.
- [ ] Membro vê somente níveis permitidos.
- [ ] Usuário de equipe sem ACL não acessa documento.
- [ ] Herança de ACL funciona.
- [ ] Subpasta com herança quebrada não vaza acesso.
- [ ] Cargo de equipe sem acesso não eleva privilégio.

### Critérios de conclusão

- [ ] Nenhuma rota usa `user_team_id` para decidir acesso.
- [ ] Original é exclusivo do admin global.
- [ ] Nível 4 está protegido em scanner, política e entrega.
- [ ] `pytest` e `ruff` passam.

---

## Prioridade 3 — Fase 3: CRUD de pastas

### Schemas e rotas

- [ ] Criar `backend/app/schemas/pasta.py`.
- [ ] Criar `backend/app/routes/pastas.py`.
- [ ] Registrar o router em `backend/app/main.py`.
- [ ] Implementar:
  - `GET /pastas/arvore`
  - `GET /pastas/{pasta_id}`
  - `POST /pastas`
  - `PATCH /pastas/{pasta_id}`
  - `DELETE /pastas/{pasta_id}`
  - `PUT /pastas/{pasta_id}/equipes`
  - `PATCH /pastas/{pasta_id}/heranca`
  - `GET /pastas/{pasta_id}/politica-niveis`
  - `PUT /pastas/{pasta_id}/politica-niveis`
  - `GET /pastas/{pasta_id}/documentos`

### Regras

- [ ] Admin cria pasta em qualquer lugar.
- [ ] Líder com `gerenciar` cria/renomeia subpasta.
- [ ] Somente admin move pasta.
- [ ] Somente admin altera ACL.
- [ ] Somente admin quebra herança.
- [ ] Somente admin exclui pasta.
- [ ] Bloquear exclusão de pasta com documentos ou subpastas.
- [ ] Prevenir ciclo ao mover pasta.
- [ ] Validar `caminho_rede` único por organização.
- [ ] Normalizar caminhos para comparação.

### Auditoria

- [ ] Registrar criação de pasta.
- [ ] Registrar alteração de pasta.
- [ ] Registrar compartilhamento/ACL.
- [ ] Registrar quebra de herança.
- [ ] Registrar exclusão/arquivamento.
- [ ] Incluir `pasta_id` no contexto da auditoria.

### Testes da Fase 3

- [ ] Criar subpasta com herança.
- [ ] Criar subpasta com herança quebrada.
- [ ] Impedir movimento cíclico.
- [ ] Impedir exclusão com conteúdo.
- [ ] Validar permissões de criação/alteração.
- [ ] Validar auditoria das operações.

### Critérios de conclusão

- [ ] Árvore de pastas respeita ACL.
- [ ] Regras de gerenciamento estão centralizadas.
- [ ] Operações administrativas geram auditoria.
- [ ] `pytest` e `ruff` passam.

---

## Prioridade 4 — Fase 4: documentos e watch

### Upload

- [ ] Trocar `teams` por `pasta_id` em `POST /documentos/upload`.
- [ ] Trocar `team_id` por `pasta_id` em `POST /documentos/upload/lote`.
- [ ] Exigir `gerenciar` na pasta para upload.
- [ ] Preencher `Documento.pasta_id`.
- [ ] Preencher `criado_por_user_id`.
- [ ] Manter `equipe_origem_id` como procedência.
- [ ] Aplicar a política de níveis da pasta no scan.

### Listagem e detalhe

- [ ] Listar documentos por pasta acessível.
- [ ] Adicionar filtro `pasta_id` em `/documentos/censurados`.
- [ ] Incluir `pasta_id`, `pasta_nome` e caminho no detalhe.
- [ ] Incluir equipes com acesso no detalhe para admin.
- [ ] Atualizar `/documentos/listar/{team_id}` ou marcar como legado.

### Watch

- [ ] Resolver pasta lógica por `caminho_rede`.
- [ ] Criar árvore automática quando não houver mapeamento.
- [ ] Auto-criadas nascem sem ACL e com `herda_acl = false`.
- [ ] Garantir que auto-criadas sejam visíveis só para admin.
- [ ] Manter dedupe global por hash.
- [ ] Aplicar política da pasta no scan.
- [ ] Registrar auditoria com contexto de pasta.

### Testes da Fase 4

- [ ] Upload em pasta com `gerenciar`.
- [ ] Upload negado sem `gerenciar`.
- [ ] Upload em pasta compartilhada.
- [ ] Listagem por pasta.
- [ ] Watch com pasta mapeada.
- [ ] Watch sem mapeamento cria pasta admin-only.
- [ ] Dedupe global continua funcionando.
- [ ] Política da pasta é aplicada no scan.

### Critérios de conclusão

- [ ] Upload só ocorre em pasta gerenciada.
- [ ] Watch respeita mapeamento e cria pastas seguras.
- [ ] Documentos aparecem na árvore correta.
- [ ] `pytest` e `ruff` passam.

---

## Prioridade 5 — Fase 5: dashboard, equipes e auditoria

### Dashboard

- [ ] Contar documentos únicos por organização.
- [ ] Contar documentos por pasta.
- [ ] Evitar duplicação de documentos compartilhados.
- [ ] Exibir “documentos acessíveis” por equipe com sobreposição explícita.
- [ ] Atualizar métricas administrativas.

### Equipes

- [ ] Mostrar pastas acessíveis por equipe.
- [ ] Mostrar pastas gerenciadas por equipe.
- [ ] Atualizar contadores de documentos.
- [ ] Exibir política de níveis por pasta.

### Auditoria

- [ ] Incluir pasta nos eventos.
- [ ] Permitir filtro por pasta.
- [ ] Atualizar exportação CSV.
- [ ] Revisar cobertura de eventos.

### Testes da Fase 5

- [ ] Documento compartilhado não duplica total.
- [ ] Contagem por equipe considera ACL.
- [ ] Filtro de auditoria por pasta.
- [ ] CSV mantém colunas esperadas.

### Critérios de conclusão

- [ ] Números do dashboard são consistentes com a ACL.
- [ ] Equipes mostram pastas e documentos corretos.
- [ ] Auditoria identifica a pasta.
- [ ] `pytest` e `ruff` passam.

---

## Prioridade 6 — Fase 6: client Tauri

### Tipos e API

- [ ] Adicionar tipos `Pasta`, `PastaArvore`, `PastaPermissao`.
- [ ] Adicionar `pasta_id` e `pasta_nome` em `Documento`.
- [ ] Adicionar `admin_organizacao` em `Usuario`.
- [ ] Criar chamadas de pastas em `client/src/api.ts`.
- [ ] Atualizar `client/src/demo.ts` com pastas fictícias.

### Telas

- [ ] Árvore de pastas na tela Documentos.
- [ ] Breadcrumb da pasta atual.
- [ ] Upload na pasta atual.
- [ ] Botão de upload só com permissão de gerenciar.
- [ ] Tela Administração → Pastas.
- [ ] Criar, renomear, mover e compartilhar pastas.
- [ ] Ligar/desligar herança.
- [ ] Mapear `caminho_rede`.
- [ ] Editar política de níveis por pasta.
- [ ] Revisão mostra pasta e equipes com acesso.
- [ ] Original integral só para admin.
- [ ] Menu de administração só para admin global.

### Estilo e estados

- [ ] Adicionar estilos de árvore, breadcrumb e badges.
- [ ] Adicionar estados vazios e erros.
- [ ] Ajustar layout responsivo da árvore.
- [ ] Atualizar modo demonstração.

### Testes da Fase 6

- [ ] `npx tsc --noEmit`.
- [ ] `npm run build`.
- [ ] Teste manual do fluxo de pastas.
- [ ] Teste manual de permissões no demo.

### Critérios de conclusão

- [ ] Usuário navega por pastas sem perder contexto.
- [ ] Upload aparece apenas quando permitido.
- [ ] Admin gerencia pastas e ACL pela UI.
- [ ] Líder não vê botão de original.
- [ ] Build do client passa.

---

## Prioridade 7 — Fase 7: testes finais e aceite

- [ ] Criar testes de ACL de pasta.
- [ ] Criar testes de herança e quebra de herança.
- [ ] Criar testes de subpasta privada.
- [ ] Criar testes de admin global.
- [ ] Criar testes de nível 4 e original.
- [ ] Criar testes de migração/backfill.
- [ ] Criar testes de watch híbrido.
- [ ] Criar E2E com duas equipes e pasta compartilhada.
- [ ] Atualizar testes existentes que usam `user_team_id`.
- [ ] Atualizar `scripts/e2e.py`.
- [ ] Rodar suíte completa.
- [ ] Rodar `ruff check`.
- [ ] Rodar `tsc --noEmit`.
- [ ] Rodar `npm run build`.
- [ ] Atualizar `estrutura_logica.md` com o que mudou.
- [ ] Atualizar `docs/instalacao.md` com pastas e ACL.

### Critérios de aceite finais

- [ ] Duas equipes leem a mesma pasta compartilhada.
- [ ] Equipe sem ACL não vê pasta nem documentos.
- [ ] Subpasta com herança quebrada não vaza.
- [ ] Só líder com `gerenciar` e admin enviam documentos.
- [ ] Só admin baixa original.
- [ ] Líder não vê dados nível 4.
- [ ] Watch cria pasta admin-only quando não mapeado.
- [ ] Documentos antigos continuam acessíveis após migração.
- [ ] Dashboard não duplica documentos compartilhados.
- [ ] Testes, lint e build passam.

---

## Pendências separadas da feature de pastas

### Fase 4.2 — Windows

- [ ] Gerar `safemask_service.exe`.
- [ ] Gerar `SafeMask.exe`.
- [ ] Instalar em VM Windows.
- [ ] Apontar `pasta_base` para share de rede.
- [ ] Validar ingestão e cifra do original.
- [ ] Abrir 2 clients (admin e membro de outra equipe).
- [ ] Validar downloads, fila, métricas e auditoria.
- [ ] Testar backup e recuperação de `chave_original.key`.

### Segurança e infraestrutura

- [ ] Adicionar `connect-src` na CSP do Tauri para o servidor real.
- [ ] Documentar que ACL do SafeMask não substitui ACL do share Windows.
- [ ] Definir se `client/src-tauri/Cargo.lock` será versionado.
- [ ] Revisar permissões de arquivo da chave de cifra no Windows.
- [ ] Definir comportamento de arquivamento de pasta.

### Administração

- [ ] Criar endpoint para promover/rebaixar admin global.
- [ ] Definir se o nome da empresa será configurável.
- [ ] Definir se supervisor pode gerenciar pasta ou somente líder.
- [ ] Definir se gerente de pasta pode arquivar documentos.

---

## Comandos de validação

```bash
# Backend
cd backend
.venv/bin/pytest
.venv/bin/ruff check .

# Client
cd client
npx tsc --noEmit
npm run build

# Documentação e diff
cd ..
grep -rn "PLANO_DESKTOP" --exclude-dir=.git --exclude-dir=node_modules .
git diff --check
```

---

## Ordem de execução recomendada

1. Fase 1 — modelo e migração.
2. Fase 2 — autorização e níveis.
3. Fase 3 — CRUD de pastas.
4. Fase 4 — documentos e watch.
5. Fase 5 — dashboard, equipes e auditoria.
6. Fase 6 — client.
7. Fase 7 — testes finais e aceite.
8. Fase 4.2 — validação Windows.

Não começar pelo client: a UI depende das rotas, ACL e políticas do backend.
