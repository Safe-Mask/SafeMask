# Perfil de índices e consultas críticas (#213)

**Data:** 01/12/2026 · **Referência:** main `0549447`.
**Escopo:** inventário do código e ensaio comparativo isolado em SQLite;
não altera índices, migrations, rotas ou configuração do SafeMask.
A medição é evidência local, não garantia de desempenho de produção.

## 1. Índices existentes

`backend/app/main.py` executa a criação de tabelas, as migrações
incrementais e as rotinas `garantir_schema_auditoria` e `garantir_indices`
de `backend/app/database.py` na inicialização. Os modelos também declaram
índices em colunas referenciadas. Em banco SQLite recém-criado pelo boot,
o catálogo confirmou os índices abaixo.

| Índice criado no boot | Coluna | Consulta beneficiada |
| --- | --- | --- |
| `idx_documentos_user_team_id` | documentos.user_team_id | junção documentos/vínculos |
| `idx_documentos_criado_em` | documentos.criado_em DESC | ordenação cronológica |
| `idx_dado_sensivel_doc_id` | dado_sensivel.doc_id | achados de um documento |
| `idx_usuario_equipe_team_id` | usuario_equipe.team_id | membros e documentos por equipe |
| `idx_log_auditoria_user_id` | log_auditoria.user_id | consultas por ator |
| `idx_usuario_organizacao_id` | usuario.organizacao_id | usuários da organização |
| `idx_equipe_organizacao_id` | equipe.organizacao_id | equipes da organização |
| `idx_log_auditoria_team_id` | log_auditoria.team_id | filtro autorizado de auditoria |
| `idx_log_auditoria_doc_id` | log_auditoria.doc_id | histórico do documento |
| `idx_log_auditoria_data_hora` | log_auditoria.data_hora DESC | período e ordenação |

As restrições únicas de `usuario_equipe(user_id, team_id)`,
`politica_nivel(team_id, tipo_entidade)` e `usuario.email` também
possuem estrutura de índice. A unicidade é parte da integridade do banco,
não deve ser removida por uma análise de performance.

### Redundância potencial

O catálogo SQLite confirmou pares não únicos de mesma coluna e ordem
(`idx_...` no boot e `ix_...` nos modelos), por exemplo
`documentos.user_team_id`, `usuario_equipe.team_id`,
`dado_sensivel.doc_id`, `log_auditoria.user_id` e os dois campos de
organização. Há ainda índices explícitos em PKs. Isso pode elevar
ocupação e custo de escrita. O efeito real depende do PostgreSQL,
das definições e da utilização; não remover nenhum índice nesta rodada.

## 2. Ensaio local executado

SQLite 3.53.1, schema inicializado pela aplicação, banco descartável;
30 equipes, 300 contas e vínculos, 30.000 documentos, 90.000 eventos.
Dados e horários inteiramente sintéticos, sem PDFs reais ou credenciais.
A carga foi determinística: vínculos distribuídos entre equipes por
`(id - 1) % 30 + 1`; documentos e eventos alternaram entre 300 vínculos
e usuários; documentos receberam nível `1 + id % 4` e ficaram inativos
quando `id % 17 = 0`. As datas partiram de 01/01/2025, com intervalo
de 12 minutos por ID. Cada evento referenciou documento da sua equipe.
Os testes de plano utilizaram recortes SQL das consultas existentes,
não o tempo ponta a ponta de uma requisição HTTP.

Após `ANALYZE` somente no banco descartável, cada consulta foi aquecida
e executada 11 vezes para cada variante. A mediana em milissegundos
inclui a leitura de todas as linhas retornadas; o controle usa
`NOT INDEXED` nas tabelas relevantes, que desabilita índices secundários
no SQLite mas mantém a possibilidade de acesso pela PK. Os resultados
das duas variantes foram comparados e eram iguais nos três cenários.

| Consulta | Resultado | Com índices (mediana, ms) | Controle (mediana, ms) |
| --- | ---: | ---: | ---: |
| Listagem de documentos ativos da equipe 17 | 941 linhas | 0,487 | 1,232 |
| Auditoria por equipe e período, 20 mais recentes | 20 linhas | 0,085 | 2,341 |
| Dashboard, total de nível 4 nas equipes 17 e 18 | 500 documentos | 0,708 | 0,882 |

Os planos do SQLite demonstraram:

- Listagem: busca por `idx_usuario_equipe_team_id` e
  `idx_documentos_user_team_id`, seguida de ordenação temporária.
  O controle percorreu documentos e procurou vínculos pela PK.
- Auditoria: busca por intervalo em `idx_log_auditoria_data_hora`;
  ordenação temporária do desempate por ID. O controle varreu a tabela.
- Dashboard: índices de vínculo/equipe e documentos; controle varreu
  documentos. O ganho medido foi menor que nos outros recortes.

Não extrapolar os números para PostgreSQL, servidor ou dados reais.
Não foram medidos locks, concorrência, escrita, P95 nem consultas ORM
com todos os joins e campos.

## 3. Consultas de referência para repetir o diagnóstico

Exemplos com IDs fictícios, em base de laboratório separada. No SQLite,
prefixar a consulta com `EXPLAIN QUERY PLAN`; no PostgreSQL, conforme a
seção seguinte, usar `EXPLAIN (ANALYZE, BUFFERS)` somente em SELECT
do ambiente autorizado. Não retirar a filtragem de equipes da API.

```sql
SELECT d.doc_id
FROM documentos d JOIN usuario_equipe v ON v.user_team_id = d.user_team_id
WHERE v.team_id = 17 AND d.ativo = TRUE
ORDER BY d.doc_id;

SELECT log_id
FROM log_auditoria
WHERE team_id = 17
  AND data_hora >= '2026-09-18 00:00:00'
  AND data_hora <= '2027-01-21 00:00:00'
ORDER BY data_hora DESC, log_id DESC LIMIT 20;

SELECT count(d.doc_id)
FROM documentos d JOIN usuario_equipe v ON v.user_team_id = d.user_team_id
WHERE v.team_id IN (17, 18) AND d.nivel_seguranca >= 4;
```

Na medição, os limites do período foram gerados como 01/01/2025
mais 75.000 e 90.000 intervalos de 12 minutos, respectivamente.
Os exemplos SQL acima representam esse período em UTC, sem fuso
gravado no SQLite. As rotas de referência são
`GET /documentos/listar/{team_id}`, `GET /auditoria` e
`GET /dashboard/overview`.

## 4. Próxima validação no PostgreSQL 15

1. Criar banco descartável com o mesmo schema e massa sintética;
   confirmar ausência de credenciais e rede de produção.
2. Conferir definições com `pg_indexes` e uso com
   `pg_stat_user_indexes`; conferir DDL, colunas, ordem, predicado e
   unicidade antes de concluir redundância.
3. Executar `EXPLAIN (ANALYZE, BUFFERS)` nas consultas completas,
   usando diferentes equipes, intervalos, páginas, tamanhos e
   distribuição dos dados. A cláusula ANALYZE executa a consulta.
4. Comparar mediana e P95 de leitura e escrita, integridade do resultado,
   uso de buffers e tamanho dos índices. Repetir e registrar versão,
   massa, condições de cache, configuração e concorrência.
5. Avaliar, somente como hipótese, índice composto para auditoria
   `(team_id, data_hora DESC, log_id DESC)` e redundância dos pares.
   Comparar em clones; não aplicar DDL sem plano, teste e autorização.
6. O logger de consultas lentas em `app/database.py` tem limiar
   `SLOW_QUERY_MS`; utilizar métricas agregadas e não expor parâmetros,
   conteúdo de documentos ou dados pessoais.

## 5. Situação de #213

O backlog descreve a otimização de consultas críticas com índices e
veio do Azure DevOps como Done. Verificamos a existência, uso e benefício
dos índices em três recortes de consultas e documentamos as hipóteses
de melhoria. Candidata ao aceite da entrega de índices existente;
a promessa de reduzir o tempo de resposta no PostgreSQL e em produção
permanece sem validação correspondente. Nenhuma mudança no banco foi
publicada. Não confundir com migrations versionadas (#212).
