# Versionamento de schema (#212)

O boot da API executa `app.migrations.aplicar`, que guarda o histórico na tabela
`schema_migrations` (versão e instante). Cada versão é marcada somente depois
de a etapa retornar com sucesso. A primeira execução em banco existente
reaplica as migrations legadas idempotentes em ordem; reiniciar não repete as
versões concluídas.

A inicialização concorrente é serializada por advisory lock de sessão no
PostgreSQL e por uma base auxiliar de lock no SQLite. As funções de migration
legadas fazem suas próprias transações: queda entre a alteração e o registro
da versão exige que a etapa possa ser repetida. Não é uma transação única
global. A versão do aplicativo que inicia o banco deve reconhecer todas as
versões registradas; rollback para código incompatível exige restaurar cópia
consistente conforme o [runbook](recuperacao-operacional.md).

Para próxima migration: adicione etapa idempotente e um ID novo em ordem no
`backend/app/main.py`; não renomeie etapas publicadas. Valide atualização de
banco legado, novo boot, reinício e retomada de falha em ambiente isolado.
Não altere o histórico manualmente.

Consulta operacional, somente leitura:

```sql
SELECT versao, aplicado_em FROM schema_migrations ORDER BY versao;
```

Teste local: `pytest tests/test_migrations_versionadas.py tests/test_migracao_organizacao.py tests/test_extensao_documento.py`.
