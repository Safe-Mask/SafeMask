# Upload em lote e recuperação de processamento (#282, #283)

A tela **Censurar documento** oferece um fluxo individual, com revisão manual, e outro automático para até 50 PDFs, com uma equipe e um nível de segurança comuns. A interface consulta os IDs aceitos e mostra status, motivo de recusa/falha e links dos concluídos, sem reenviar os arquivos.

- `POST /documentos/upload/lote`: multipart repetindo `files`, com `team_id` e `nivel_seguranca`; 202 significa que a ingestão foi avaliada, não concluída.
- `GET /documentos/fila/status?doc_ids=12&doc_ids=13`: estado por ID, `motivo` e `pode_reprocessar`. IDs inexistentes ou sem autorização recebem a mesma indicação de indisponibilidade.
- `POST /documentos/fila/12/reprocessar`: 202 para documentos de lote em ERRO, quando o solicitante é o autor ou supervisor/líder da equipe, e o SHA-256 do original confere.

Os volumes de banco e uploads devem persistir após reinícios. As colunas `fila_lote` e `erro_processamento` identificam as tarefas de lote sem detalhes sensíveis nos erros; são adicionadas de modo idempotente no boot. A migration 007 marca os lotes legados identificados pelo evento `lote_aguardando`, antes do agendamento de retenção da auditoria. Assim, continuam reconhecidos mesmo se o evento expirar. Lotes identificados também podem ser reprocessados.

Na inicialização da API, são reagendados documentos ativos AGUARDANDO ou PROCESSANDO identificados como lote pela coluna `fila_lote` ou por evento legado `lote_aguardando`. Registros sem evidência de lote não são reprocessados automaticamente. Antes da execução, o worker adquire lock por ID, no PostgreSQL via advisory lock de sessão separado dos commits da tarefa; no SQLite de testes, trava no processo (não executar SQLite com múltiplos workers). Uma queda libera o lock. A nova tentativa reutiliza o ID, substitui os achados da tentativa anterior e conclui somente se o scan produzir uma versão. Falhas ficam em ERRO. O worker produz a saída em diretório temporário privado e publica um nome exclusivo por documento e tentativa, sem sobrescrever censurados legados ou de outras equipes. A entrega censurada e parcial não serve documento pendente ou com erro; saída de lote ausente não recorre a versões de outros documentos.

Se a resposta do envio HTTP for perdida, consulte as listagens antes de reenviar: a recuperação de tarefas persistidas não é idempotência de requisições HTTP repetidas. O recurso não implica backup ou disponibilidade contínua.

## Verificação

No backend, `python -m pytest -q tests/test_upload_lote.py tests/test_frontend_lote.py` exercita recuperação, duplicação, concorrência, retry, migração e envio/polling JS com DOM/fetch simulados. O teste de integração real do navegador é `SAFEMASK_TESTE_INTERFACE=1 python -m pytest -q tests_interface/test_fluxo_principal.py -k lote` (requer Chromium do Playwright). Verificar no PostgreSQL e navegador locais da equipe, com dados fictícios, antes de publicar.
