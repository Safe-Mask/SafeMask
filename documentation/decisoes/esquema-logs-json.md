# Definição do esquema JSON de logs (#146)

**Referência:** contrato proposto em main `4f50bd1`, 01/12/2026.
**Implementação local:** integração do emissor da trilha de auditoria, sem
ativação de coletor ou política de retenção em servidor.
Relacionadas: #93, #114 (padronização), #151 (integração), #119 (retenção).

## Situação atual

A função `registrar` em `backend/app/core/audit.py` persiste eventos em
`log_auditoria` (`backend/app/models/log_auditoria.py`): identificador, ator,
ação, horário, IP, referências de documento/equipe/cargo/alvo, resultado e
detalhe. As rotas de consulta e CSV aplicam as permissões de supervisor/líder
nas suas equipes; o JSON atual de `GET /auditoria` é uma representação para a
interface que inclui nomes. O canal `safemask.audit.json` agora emite este contrato exclusivamente para
eventos da trilha e erros do próprio registro. Os demais logs técnicos
(scanner, SQL, Uvicorn etc.) não foram convertidos neste escopo.

O contrato abaixo descreve a saída estruturada da trilha, não o
formato do endpoint. Não copiar indiscriminadamente nomes e títulos
da API para o log operacional. A trilha persistida continua sendo a fonte
de auditoria; se sua gravação falhar, emitir evento técnico seguro.

## Formato canônico (v1)

Uma linha JSON UTF-8 por evento (JSON Lines); data UTC ISO 8601, código curto
de evento, resultado e contexto por identificador. Campos ausentes de
contexto usam `null`. Ações de auditoria devem vir das constantes
`ACAO_*` do backend; ações técnicas de uma lista controlada, nunca texto
de usuário. O código abaixo é o contrato para a integração:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "SafeMask evento v1",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "schema_version", "data_hora", "tipo", "nivel", "acao", "resultado",
    "contexto", "motivo", "duracao_ms"
  ],
  "properties": {
    "schema_version": {"const": 1},
    "data_hora": {"type": "string", "format": "date-time", "pattern": "(Z|\\+00:00)$"},
    "tipo": {"enum": ["auditoria", "operacional"]},
    "nivel": {"enum": ["INFO", "WARNING", "ERROR"]},
    "acao": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,99}$"},
    "resultado": {"enum": ["sucesso", "negado", "erro"]},
    "contexto": {
      "type": "object",
      "additionalProperties": false,
      "required": ["log_id", "user_id", "doc_id", "team_id", "cargo_id", "alvo_user_id"],
      "properties": {
        "log_id": {"type": ["integer", "null"], "minimum": 1},
        "user_id": {"type": ["integer", "null"], "minimum": 1},
        "doc_id": {"type": ["integer", "null"], "minimum": 1},
        "team_id": {"type": ["integer", "null"], "minimum": 1},
        "cargo_id": {"type": ["integer", "null"], "minimum": 1},
        "alvo_user_id": {"type": ["integer", "null"], "minimum": 1}
      }
    },
    "motivo": {
      "enum": [null, "cargo_insuficiente", "fora_do_escopo", "autenticacao_falhou",
        "limite_tentativas", "falha_processamento", "arquivo_invalido",
        "arquivo_ausente", "integridade_invalida", "indisponibilidade",
        "falha_registrar_auditoria"]
    },
    "duracao_ms": {"type": ["integer", "null"], "minimum": 0}
  }
}
```

### Exemplos sintéticos

```json
{
  "schema_version": 1,
  "data_hora": "2026-12-01T13:00:00Z",
  "tipo": "auditoria",
  "nivel": "WARNING",
  "acao": "ver_original",
  "resultado": "negado",
  "contexto": {"log_id": 20, "user_id": 3, "doc_id": 9, "team_id": 4, "cargo_id": 1, "alvo_user_id": null},
  "motivo": "cargo_insuficiente",
  "duracao_ms": 12
}
```

```json
{
  "schema_version": 1,
  "data_hora": "2026-12-01T13:00:01Z",
  "tipo": "operacional",
  "nivel": "ERROR",
  "acao": "processar_documento",
  "resultado": "erro",
  "contexto": {"log_id": null, "user_id": null, "doc_id": 9, "team_id": 4, "cargo_id": null, "alvo_user_id": null},
  "motivo": "indisponibilidade",
  "duracao_ms": 1500
}
```

## Mapeamento, segurança e validação

- Horário de ocorrência e IDs vêm da trilha; `tipo`, `nivel`, motivo e
  duração são metadados do emissor. `resultado` é o resultado da operação,
  não o sucesso de gravar um log: a ação `login_falha` deve significar
  tentativa recusada mesmo que a gravação tenha funcionado.
- `ip_origem` permanece na trilha de acesso restrito; não é replicado no
  logger operacional por padrão. Revisar confiança de proxy antes de usar
  IP encaminhado como evidência. Atores e referências podem identificar
  pessoas indiretamente; acesso e retenção necessitam de controle.
- Nunca emitir conteúdo dos PDFs, prompt/resposta da IA, nomes, e-mails, senhas,
  headers de autorização, parâmetros SQL, JWT, hashes de arquivo, chaves ou
  caminho de armazenamento. Proibir mensagens livres de entrada externa.
  Usar somente códigos controlados, não incluir exceptions/stack traces com
  dados sem sanitização.
- O logger operacional não substitui controles de autorização nem auditoria.
  A [retenção da trilha](retencao-da-auditoria.md) pertence à entrega anterior (#99);
  trate a retenção de logs do processo separadamente.
- Validar o formato `date-time` explicitamente no validador JSON Schema;
  sem essa opção, a verificação de datas pode ser apenas informativa.
  Os exemplos sintéticos foram aceitos e quatro entradas inválidas
  (campo extra, resultado desconhecido, fuso não UTC e data inválida)
  foram rejeitadas em validação local.
- Na integração (#151), testar eventos de sucesso, recusa e falha, campos
  nulos, versão, data, estabilidade e ausência de segredos; rejeitar formato
  inválido e campos extras. O campo `acao` também precisa de allowlist no
  emissor (o regex do schema não valida semântica).

## Integração local (#151 / #114)

`app.core.audit.registrar` mantém a escrita no banco, faz uma captura dos
metadados públicos do evento antes da confirmação e emite uma única linha JSON
somente depois do `commit` externo (inclusive quando chamado com `commit=False`
ou dentro de um savepoint). Rollback ou encerramento da transação descarta
os eventos pendentes. O canal dedicado não propaga a mensagem para o logger
raiz; a saída padrão é stderr do processo. `duracao_ms` fica nulo, pois o
helper não mede a duração real da operação. Falhas de login e bloqueios são
classificadas como `negado`, mesmo quando o registro foi bem-sucedido.

Falha no banco produz apenas um evento operacional de erro controlado, sem
serializar a exceção. Falha no coletor não invalida uma operação já confirmada.
A saída é best-effort: não é uma fila durável, não é uma segunda trilha de
imutabilidade e não garante que uma queda entre commit e emissão não perca
uma linha JSON. A trilha persistida é a referência.

Verificação em banco fictício: `cd backend && python -m pytest -q tests/test_logs_estruturados.py`.
Os testes capturam a linha real emitida, exercitam login HTTP, transações,
rollback, savepoint, falha do banco/coletor, ações permitidas e ausência de
conteúdos privados. A padronização de toda saída técnica e a configuração do
coletor/rotação no ambiente operacional não fazem parte desta mudança.
