# Levantamento das diferenças entre tabelas do SafeMask (#101)

**Referência:** modelos e migrações da main `4f50bd1`, 01/12/2026.
**Escopo:** schema declarativo e alterações legadas reconhecidas pelo código.
Não consultamos banco real; o schema efetivamente instalado deverá ser
comparado com a consulta somente leitura abaixo em uma cópia de laboratório.

## 1. Dicionário de tabelas

| Tabela | Chave primária e vínculos | Finalidade / campos relevantes |
| --- | --- | --- |
| `organizacao` | `organizacao_id` | raiz de isolamento; nome, criado_em |
| `usuario` | `user_id`; organização | identidade, e-mail único, senha_hash, token_version |
| `cargo` | `cargo_id` | nome único, nivel, descricao |
| `equipe` | `team_id`; organização | grupo, nome, descricao |
| `usuario_equipe` | `user_team_id`; usuário, equipe, cargo | associação N:N usuário/equipe; par (user_id, team_id) único |
| `documentos` | `doc_id`; user_team_id | arquivo, nível de segurança, extensão, tamanho, hash_documento, chave_criptografica, caminho_storage, ativo, status_processamento, cpf_censurados |
| `dado_sensivel` | `sensivel_id`; doc_id | tipo_entidade, conteudo_hash, pagina, coordenadas JSONB, espaco_coordenadas, nivel_requerido |
| `politica_nivel` | `politica_id`; team_id | regra por tipo_entidade e nível; par (team_id, tipo_entidade) único |
| `log_auditoria` | `log_id`; usuário que agiu; documento, equipe, cargo e alvo opcionais | acao, ip_origem, data_hora, resultado, detalhe |

Fonte: `backend/app/models/*`. Em PostgreSQL, `coordenadas` é JSONB; na suíte
SQLite, há adaptação para JSON. Não presumir equivalência total entre dialetos.

```text
organizacao ──1:N── usuario
      │                 │
      └──1:N── equipe ──┼── usuario_equipe ──N:1── cargo
                    │   │         │
                    │   └─────────┘
                    │             └──1:N── documentos ──1:N── dado_sensivel
                    └──1:N── politica_nivel
log_auditoria -> usuario (ator obrigatório), doc/equipe/cargo/usuario (alvo opcional)
```

O banco armazena metadados e caminhos; não guarda os PDFs em colunas binárias.
`hash_documento` é SHA-256 do conteúdo do original. `chave_criptografica` é
um SHA-256 de valores de base (hash, usuário e instante), não prova de uma chave
de cifragem do conteúdo. Não usar esses campos como evidência de criptografia
ou autorização. Os arquivos são independentes do ciclo de vida do código.

## 2. Diferenças de schemas legados reconhecidas pelo código

No boot, `app/main.py` executa `Base.metadata.create_all`, funções
`garantir_schema_*`, normalização de extensões, índices e `seed_cargos`.
`create_all` não atualiza tabelas existentes. As mudanças abaixo estão
explicitamente previstas em `backend/app/database.py`:

| Tabela | Antes / divergência prevista | Ajuste atual | Impacto |
| --- | --- | --- | --- |
| `organizacao` | tabela inexistente | criação | raiz para os usuários/equipes legados |
| `usuario`, `equipe` | sem organizacao_id | coluna inteira; backfill dos nulos para organização legada | impedir acesso cruzado; confirmar FK e ausência de órfãos em bases antigas |
| `usuario` | sem token_version | inteiro NOT NULL DEFAULT 0 | invalidação de tokens em troca de senha |
| `equipe` | sem descricao | coluna TEXT | preservar descrição no cadastro |
| `documentos` | sem cpf_censurados | inteiro NOT NULL DEFAULT 0 | métricas; zero legado não comprova ausência de dados |
| `documentos` | extensão vazia ou iniciada por ponto | normalização para pdf ou extensão sem ponto | nomes de download consistentes |
| `dado_sensivel` | sem espaco_coordenadas | VARCHAR(10) NOT NULL DEFAULT 'pdf' | distinguir coordenadas PDF e pixels de OCR |
| `log_auditoria` | sem colunas de contexto | doc_id, team_id, cargo_id, alvo_user_id, resultado (default sucesso), detalhe | filtragem e trilha de entrega; contexto antigo pode continuar nulo |

O modelo declarativo cria FK de organização para tabelas novas, mas o DDL
incremental legado acrescenta `organizacao_id INTEGER` sem FK explícita.
Não declarar que todos os bancos antigos têm as mesmas constraints; primeiro
inspecionar e resolver órfãos. Os índices existentes/novos em
`garantir_indices` e `garantir_schema_auditoria` cobrem chaves de vínculos,
organização, documentos e contexto/datas da auditoria. Não há migração
versionada reversível que permita presumir rollback de schema.

## 3. Dependências e riscos de integração

- `usuario_equipe` é a referência dos documentos; apagar usuário/equipe/vínculo
  pode afetar documentos por cascata. A rota de remover membro recusa quando
  existem documentos e protege o último líder. Não contornar essa regra por SQL.
- `dado_sensivel` depende de `documentos` com cascata. `log_auditoria`
  preserva eventos com FKs de contexto SET NULL quando entidades são apagadas,
  mas o ator obrigatório tem CASCADE. Retenção de auditoria ainda precisa de
  decisão e validação (#119, #99).
- `politica_nivel` é a regra configurada por equipe; `dado_sensivel`
  registra o nível usado para um achado já processado. Não confundir configuração
  nova com atualização retroativa dos itens existentes.
- `cargo.nivel` (1 a 3) é distinto de `documentos.nivel_seguranca` (1 a 4).
- Hash e existência dos arquivos devem ser validados em fluxo autorizado
  (#280); referências compartilhadas exigem cuidado na exclusão.

## 4. Consulta comparativa somente leitura (PostgreSQL de laboratório)

Use conta somente leitura, esquema confirmado e ambiente isolado; não executar
no banco publicado. Não extrair valores de usuários, e-mails ou documentos.
Compare o arquivo de saída do schema anterior com o atual.

```sql
BEGIN READ ONLY;
SELECT table_name, ordinal_position, column_name, data_type,
       is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN ('organizacao','usuario','cargo','equipe','usuario_equipe',
                    'documentos','dado_sensivel','politica_nivel','log_auditoria')
ORDER BY table_name, ordinal_position;

SELECT c.table_name, c.constraint_name, c.constraint_type,
       k.column_name, k.ordinal_position
FROM information_schema.table_constraints c
LEFT JOIN information_schema.key_column_usage k
  ON k.constraint_name = c.constraint_name
 AND k.constraint_schema = c.constraint_schema
 AND k.table_name = c.table_name
WHERE c.table_schema = 'public'
  AND c.table_name IN ('organizacao','usuario','cargo','equipe','usuario_equipe',
                      'documentos','dado_sensivel','politica_nivel','log_auditoria')
ORDER BY c.table_name, c.constraint_name, k.ordinal_position;

SELECT tablename, indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename IN ('organizacao','usuario','cargo','equipe','usuario_equipe',
                   'documentos','dado_sensivel','politica_nivel','log_auditoria')
ORDER BY tablename, indexname;

-- Apenas contagens; executar depois de confirmar que as colunas existem.
SELECT count(*) AS usuarios_sem_organizacao
FROM usuario u LEFT JOIN organizacao o ON o.organizacao_id = u.organizacao_id
WHERE o.organizacao_id IS NULL;
SELECT count(*) AS equipes_sem_organizacao
FROM equipe e LEFT JOIN organizacao o ON o.organizacao_id = e.organizacao_id
WHERE o.organizacao_id IS NULL;
SELECT count(*) AS vinculos_inconsistentes
FROM usuario_equipe ue
JOIN usuario u ON u.user_id = ue.user_id
JOIN equipe e ON e.team_id = ue.team_id
WHERE u.organizacao_id IS DISTINCT FROM e.organizacao_id;
ROLLBACK;
```

O último `ROLLBACK` termina a transação de leitura; não desfaz migrations da
aplicação. Exportar apenas metadados necessários, sem segredos ou dados reais.

## 5. Encaminhamento

1. Validar a lista acima e comparar schema/constraints/índices de cópias
   descartáveis usando os testes `test_migracao_organizacao.py`,
   `test_auditoria_contexto.py`, `test_extensao_documento.py` e
   `test_isolamento_organizacao.py`.
2. Caso haja diferença, registrar tabela, coluna, tipo, nulabilidade, default,
   FK/índice, impacto, responsável e decisão. Não executar ALTER/DROP no
   ambiente real durante este levantamento.
3. Antes de alterar schema, manter backup coordenado e seguir
   [rollback por versão](../operacao/rollback-por-versao.md).
4. Para #101, apresentar este inventário ao DBA e registrar a comparação no
   laboratório. Esta entrega não comprova migração nem consistência no banco
   publicado; a consulta comparativa não foi executada nesta revisão.
