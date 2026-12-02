# Revisão após a entrega de 02/12/2026

Base publicada: [ff83ca1](https://github.com/Safe-Mask/SafeMask/commit/ff83ca1b43927d3e99718d32b363b9c35d43b105).
Esta revisão é local, sem alteração das issues ou implantação.

- GitHub Actions: [CI backend #68](https://github.com/Safe-Mask/SafeMask/actions/runs/46969475307)
  e [Vercel #125](https://github.com/Safe-Mask/SafeMask/actions/runs/46969475288)
  concluídos com sucesso. A suíte local repetida na base publicada resultou em
  746 testes aprovados, 4 ignorados previstos e zero falhas. O CI contempla
  backend, navegador e Docker Compose com PostgreSQL 15.
- Não confundir a execução bem-sucedida do pipeline com homologação de um
  servidor real, aprovação de tratamento de dados pessoais ou verificação de HA.

## #82 — Interface do usuário (Dashboard)

O dashboard com indicadores (#91) e métricas/exportação (#97) foi entregue no
commit acima. Os critérios relacionados #113, #115, #116, #147–#150 e #152
estão encerrados. As funcionalidades de filtros por equipe/data, lista de
documentos recentes/prioritários, conformidade, evolução por equipe e relatórios
CSV/PDF foram verificadas em Chromium. A evidência consta em
[entrega-2026-12-02.md](entrega-2026-12-02.md) e
[relatorios-dashboard.md](relatorios-dashboard.md).
O caminho para aceite do épico é a entrega funcional já publicada, não novas
mudanças de aparência ou promessa de métricas de risco certificadas.

## #92 — Estrutura de banco e performance de consultas

As entregas filhas #209 (modelo), #212 (migrações versionadas) e #213 (índices)
estão fechadas. O ensaio complementar executou a API da revisão publicada em
PostgreSQL 16.2 descartável. Massa gerada integralmente para laboratório:
30 equipes, 300 contas, 301 vínculos, 30 mil documentos (metadados sintéticos)
e 90 mil eventos. 43 índices consultados no catálogo público.

Comparação SQL: 11 medições de cada consulta com cache aquecido, alternando as
opções de index scan, index-only scan e bitmap scan; não houve remoção de
índice. Resultados das consultas iguais nos dois modos.

| Consulta SQL | Linhas | Mediana com índices disponíveis | Mediana com index scans desativados |
|---|---:|---:|---:|
| Listagem de documentos ativos de uma equipe | 941 | 3,143 ms | 3,015 ms |
| Auditoria da equipe por período (até 20) | 20 | 1,015 ms | 5,981 ms |
| Agregado de documentos ativos de duas equipes | 1 | 2,099 ms | 2,024 ms |

O planejador escolheu varredura sequencial nos casos de listagem e agregado;
para auditoria utilizou `idx_log_auditoria_data_hora`, com redução de tempo
mediano no cenário. Não concluir que todo índice reduz toda consulta.

Chamadas HTTP reais da API, em TestClient local e mesmo banco: 11 medições
por rota; todas retornaram 200.

| Rota | Mediana | Máximo observado |
|---|---:|---:|
| `GET /documentos/listar/17` | 159,748 ms | 204,419 ms |
| `GET /auditoria` (equipe e período) | 4,729 ms | 9,185 ms |
| `GET /dashboard/overview` | 10,433 ms | 49,863 ms |

Não é teste de concorrência, rede externa, infraestrutura de produção ou SLA.
O cluster de laboratório foi encerrado. Evidência complementar a
[indices-e-consultas.md](indices-e-consultas.md).

## #187 e #78 — interpretação de categorias

O item original no Azure DevOps descreve grupo/equipe e categorias. As tabelas
`equipe`, `cargo` e `usuario_equipe` existem, com vínculo e níveis de acesso
validados. RF-007 da Especificação de Requisitos descreve a lista de equipes
categorizada, mas não estabelece um catálogo adicional de categorias de grupos
ou suas regras. A [hierarquia](../decisoes/hierarquia-usuarios.md) documenta
categorias de perfis. Confirmar se a categoria mencionada em #187 significa cargo
ou classificação independente da equipe antes de criar outra tabela. Manter
#187 e a conclusão geral de #78 em revisão até resolver essa dúvida.

## #100 e #85 — deploy e rollback

O CI e Vercel do commit publicado passaram, mas eram workflows independentes.
A proposta local muda o disparo do Vercel para somente após CI bem-sucedido
de push da própria main, usando o SHA exato do teste e recusando revisões
ultrapassadas. Esta guarda é pré-deploy, não garante atomicidade durante o build. Não modifica deploy automático do Render ou eventual integração Git direta do Vercel. O script de guarda
é testado localmente; a execução real do novo workflow exige publicação e CI.
Os ensaios anteriores de rollback e restauração estão em
[ensaio-postgresql-rollback-restauracao.md](ensaio-postgresql-rollback-restauracao.md).
Não declarar rollback operacional ou alta disponibilidade aprovados somente
com esse gate de publicação.

## Triagem consolidada das 41 issues em aberto

A tabela distingue entrega local e homologação. Nenhuma issue foi fechada
por esta revisão. Os épicos/recursos só devem ser encerrados após conferência
das tarefas filhas e dos critérios correspondentes.

| Issues | Estado nesta revisão | Próximo critério |
| --- | --- | --- |
| #82, #92 | Entregas já publicadas e evidência complementar | Revisão para encerramento |
| #128, #114 | Máscara RF-019 e logs próprios JSON v1 preparados localmente | Revisão, commit e CI; consultar limites dos respectivos testes |
| #145, #112, #96 | Expurgo com simulação, opt-in, auditoria e exemplo de cron desativado | Homologar prazo, impedimentos, backups e ativação do agendamento |
| #154, #118, #156, #161, #98, #83 | Backup coordenado, monitor e restauração sintética preparados; ensaio de laboratório | Configurar agendamento/destino/alerta de produção e verificar HA |
| #100, #85 | Gate de CI para deploy Vercel proposto; rollback documentado | Validar pipeline real e configurações de serviços externos |
| #284, #94, #88, #79 | Maior rigor de cobertura, máscara e teste local; Gemini e PDF híbrido pendentes | Completar detecção, testes reais do provedor e proteção de todas as versões |
| #281, #278 | Documentação e política de dados fictícios revisadas | Revisão pela equipe, roteiro reproduzido e aprovação do escopo |
| #234, #86 | Integração Gemini ausente na base | Implementação opt-in, credencial autorizada e teste exclusivamente sintético |
| #187, #78 | Equipes, cargos e vínculos implementados; significado de categorias em aberto | Confirmar interpretação de categoria e aceite do épico |
| #280, #90, #81 | Hash de ingestão e proteção parcial existentes; integridade global pendente | Definir tratamento de artefatos legados e verificar bytes antes da entrega |
| #132, #131, #135, #134, #106, #107, #89, #80 | Proposta AES-256, chave única e fluxo autorizado, sem implementação de cifragem | Definir cofre, recuperação, rotação, migração, testes e aprovação |
| #133, #136, #108, #95 | RBAC preservado, proposta para aprovação e autorização extraordinária | Definir escopo, perfil aprovador, prazo, revogação e exceção à matriz |
| #84 | Auditoria já publicada e logs operacionais aprimorados localmente | Conferir escopo do épico e homologação da padronização |

Detalhes dos critérios sensíveis:
[pendências críticas](../decisoes/pendencias-criticas-proximo-lote.md),
[logs](../decisoes/esquema-logs-json.md),
[tarjas e e-mail](tarjas-e-email-rf019.md),
[recuperação](../operacao/recuperacao-operacional.md) e
[expurgo](../operacao/expurgo-documentos.md).

## Validação integrada local

- Backend: 809 testes aprovados, 4 ignorados previstos, nenhuma falha,
  incluindo ensaio de backup/restauração PostgreSQL 16.2 explicitamente ativado.
- Interface: 6 testes reais Chromium/Playwright aprovados na versão anterior
  à inclusão do comando administrativo de expurgo, que não modifica a API
  de interface ou o frontend.
- Backup: 11 testes aprovados, incluindo ensaio PostgreSQL com 11 tabelas,
  23 registros e 2 PDFs fictícios restaurados, login e isolamento.
- Ruff: sem erros. Não foram usados dados reais, credenciais de produção nem
  API Gemini; nenhuma rotina destrutiva ou agendamento foi ativado.

Para a rodada complementar das 15 issues, consulte [matriz de aceite e evidências](rodada-15-issues.md).
