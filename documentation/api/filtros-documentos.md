# Listagem de documentos com filtros (#205)

`GET /documentos/censurados` continua aceitando chamadas sem parâmetros e mantém o formato de resposta anterior. Inclui agora o campo `status_processamento` em cada item.

| Parâmetro opcional | Comportamento |
| --- | --- |
| `team_id` | Restringe aos documentos de uma equipe da qual o usuário é membro. |
| `busca` | Trecho literal do título, sem distinção entre maiúsculas e minúsculas. |
| `nivel_seguranca` | Nível inteiro de 1 a 4. |
| `status_processamento` | AGUARDANDO, PROCESSANDO, CONCLUIDO ou ERRO. |
| `data_inicio`, `data_fim` | Datas YYYY-MM-DD, inclusivas, em UTC. |

Os filtros são combinados com AND. Parâmetros inválidos ou período invertido resultam em HTTP 422. Um filtro de equipe não acessível devolve lista vazia, sem indicar sua existência. Documentos inativos e de outras organizações não são apresentados. A ordenação é do mais recente para o mais antigo; em caso de empate, pelo ID decrescente.

Validação local: `pytest tests/test_filtros_documentos.py tests/test_acesso_documentos_equipe.py tests/test_vazamento_e_metricas.py` (19 testes aprovados).
