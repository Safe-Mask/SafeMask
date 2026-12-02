# Estratégia proposta de rollback por versão (#162)

**Referência:** main `4f50bd1`, 01/12/2026.
**Status:** estratégia documentada, com ensaios de versões compatíveis em
[SQLite](../validacao/ensaio-rollback-restauracao.md) e
[PostgreSQL 16.2](../validacao/ensaio-postgresql-rollback-restauracao.md).
A automação de deploy do frontend proposta nesta rodada aguarda aprovação
do CI e a conferência do SHA; validar a execução no GitHub após publicação.
Aprovação do responsável de deploy é obrigatória antes de publicar ou reverter.

## Princípios

- Uma release é o SHA Git aprovado + versão/digest das imagens e dependências,
  configuração de ambiente (referência aos segredos, não seus valores) e versão
  compatível do banco. Registrar a última release conhecida como saudável.
- Código e dados têm ciclos distintos. Compose preserva volumes `banco`,
  `dados` e `segredos`; a pasta configurável fica fora da árvore de código.
- A API executa `create_all` e migrações incrementais `garantir_schema_*` no
  boot, inclusive backfill. Não existe garantia de migração reversa automática;
  um checkout antigo pode não entender o schema novo.
- Não usar `git reset --hard`, force-push, `docker compose down -v`, remover
  volumes ou tentar desfazer DDL manualmente em produção.
- O workflow `.github/workflows/vercel-merge.yml` aguarda o resultado
  bem-sucedido do CI de um push da própria `main`, usa o SHA testado e
  confere se ainda é a revisão atual antes de publicar no Vercel. Não
  publica por CI de PR ou fork. A guarda do SHA é feita antes da etapa
  Vercel, não é uma garantia atômica caso haja novo push durante o build.
  Confirmar se o projeto Vercel não tem outra integração Git que contorne
  este workflow. Esse controle não interfere no deploy de Render; não
  presumir que um commit sozinho reverte todas as instâncias.

## Preparação de uma release

1. Revisar PR/diff, CI e alterações de schema, autorização e armazenamento.
   Metadata de release: SHA, versão anterior, imagens, alterações de schema,
   horário, aprovador, backup e critérios de retorno.
2. Reproduzir a candidata em projeto Compose isolado com dados fictícios,
   sem serviços/credenciais de produção. Conferir smoke test abaixo.
3. Na janela autorizada, coordenar cópia íntegra de banco + arquivos + segredo
   conforme [recuperação](recuperacao-operacional.md). Fazer cópia anterior à
   atualização, anotar RPO/RTO esperados e preservar release anterior.
4. Publicar só depois da aprovação da equipe. Monitorar logs sem dados pessoais,
   disponibilidade, login, uploads e auditoria. Se houver fila, aguardar ou
   controlar tarefas antes de trocar a release.

## Critérios de decisão

| Sintoma | Ação |
| --- | --- |
| API não saudável, login sistematicamente indisponível | Pausar novas operações; avaliar rollback |
| Falha de acesso por cargo ou exposição de original | Interromper acesso afetado imediatamente, acionar segurança, não entregar PDFs até validação |
| Falha de processamento/rollback de dados | Preservar dados, avaliar compatibilidade dos arquivos e schema |
| Degradação somente visual/documental | Preferir correção pequena após teste; não restaurar banco sem necessidade |

## Procedimento de retorno

**Caso A — somente código, banco e arquivos comprovadamente compatíveis.**
Pare gravações; preserve snapshot atual. Em clone separado, disponibilize a
última release saudável usando SHA anotado (ou imagens aprovadas); valide contra
uma cópia do estado atual em laboratório. Só depois substitua a versão da API
e telas no servidor autorizado, preservando volumes e configuração. No GitHub,
caso a equipe queira desfazer commits, prefira um PR de reversão explícito
(`git revert <sha>`, testado, sem reescrever histórico). Não executar
automaticamente contra a main. Mesmo com schema compatível, retornar à
release anterior pode reintroduzir vulnerabilidades já corrigidas. Não
retornar a uma release vulnerável sem mitigação ou isolamento; suspenda
entregas inseguras até homologação. Alinhar o pipeline legado se estiver habilitado.

**Caso B — schema/dados incompatíveis ou arquivos danificados.**
Não inicialize a versão velha sobre a base nova sem comprovação de
compatibilidade. Em laboratório, restaure a cópia coordenada pré-release
segundo o runbook. Compare acessos, documentos e auditoria. Se aprovada,
planejar migração/virada controlada. Atenção: retornar ao backup perde
operações posteriores; contabilizar e reconciliar o que for recuperável,
sem copiar gravações cegamente. Exige aprovação específica sobre a perda.

## Smoke test para release e retorno

| Passo (ambiente separado, dados fictícios) | Resultado esperado |
| --- | --- |
| Abrir API e telas; consultar saúde dos containers | serviços saudáveis |
| Login como líder, supervisor, membro | sessão e vínculos corretos |
| Abrir original e tarjado com líder | PDFs corretos; trilha de entrega |
| Membro pede original e documento de outra equipe | recusa adequada; sem vazamento |
| Upload textual e digitalizado | conclusão ou falha explícita; versão válida |
| Abrir documentos existentes e filtro de auditoria | dados preservados |
| Reiniciar API | banco, arquivos, segredo e fila persistidos; recuperação validada em #282 |

Exercício proposto: levantar candidata e última release em projetos Compose
distintos e portas diferentes; usar dados fictícios, backup anterior e tabela
de smoke test; simular falha em ambiente de laboratório, ensaiar Caso A ou B
conforme schema e verificar retorno. Não afetar a instância publicada.

## Evidência de aceite

Preencher versão candidata, versão restaurada, commit, horário e ambiente,
quem autorizou, tipo de rollback, backup, resultado de cada teste e perda de
dados observada. Registrar falhas e ações corretivas. A evidência do ensaio
local está no [relatório de validação](../validacao/ensaio-rollback-restauracao.md).
O [ensaio posterior com PostgreSQL 16.2](../validacao/ensaio-postgresql-rollback-restauracao.md)
registra a troca entre duas revisões funcionalmente diferentes e o retorno
com os smoke tests da API aprovados (#160, Caso A). O exercício operacional
com Compose e servidor permanece pendente; o runbook não garante disponibilidade.

A [validação complementar de 02/12/2026](../validacao/ensaio-deploy-contingencia-2026-12-02.md)
exercitou a guarda com Git local e a troca entre `ff83ca1` e a candidata
com PostgreSQL 16.2 fictício. O gate real e as configurações externas
continuam dependentes de publicação/homologação.
