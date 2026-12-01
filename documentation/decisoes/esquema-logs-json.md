# Definição do esquema JSON de logs (#146)

**Referência:** main `4f50bd1`, 01/12/2026. **Status:** proposta de contrato para
aprovação; nenhum logger, rota, banco ou configuração foi alterado nesta entrega.
Relacionadas: #93, #114 (padronização), #151 (integração), #119 (retenção).

## Situação atual

A função `registrar` em `backend/app/core/audit.py` persiste eventos em
`log_auditoria` (`backend/app/models/log_auditoria.py`): identificador, ator,
ação, horário, IP, referências de documento/equipe/cargo/alvo, resultado e
detalhe. As rotas de consulta e CSV aplicam as permissões de supervisor/líder
nas suas equipes; o JSON atual de `GET /auditoria` é uma representação para a
interface que inclui nomes. Os logs técnicos de Python ainda não usam um
contrato JSON único.

O contrato abaixo descreve uma futura saída de logs estruturados, não o
formato atual do endpoint. Não copiar indiscriminadamente nomes e títulos
da API para o log operacional. A trilha persistida continua sendo a fonte
de auditoria; se sua gravação falhar, emitir evento técnico seguro.

## Formato canônico proposto (v1)

Uma linha JSON UTF-8 por evento (JSON Lines); data UTC ISO 8601, código curto
de evento, resultado e contexto por identificador. Campos ausentes de
contexto usam `null`. Ações de auditoria devem vir das constantes
`ACAO_*` do backend; ações técnicas de uma lista controlada, nunca texto
de usuário. O código abaixo é o contrato para implementação posterior:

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
  Política de retenção e expurgo é decisão pendente; não configurar exclusão
  automática sem aprovação e prova de recuperação.
- Validar o formato `date-time` explicitamente no validador JSON Schema;
  sem essa opção, a verificação de datas pode ser apenas informativa.
  Os exemplos sintéticos foram aceitos e quatro entradas inválidas
  (campo extra, resultado desconhecido, fuso não UTC e data inválida)
  foram rejeitadas em validação local.
- Na integração (#151), testar eventos de sucesso, recusa e falha, campos
  nulos, versão, data, estabilidade e ausência de segredos; rejeitar formato
  inválido e campos extras. O campo `acao` também precisa de allowlist no
  emissor (o regex do schema não valida semântica).

**Aceite documental:** contrato JSON Schema v1, exemplos, regra de mapeamento e
requisitos de privacidade descritos. A implementação de emissão estruturada e
teste de integração permanecem abertos. Não afirmar que o sistema já grava
este JSON ou que a trilha tem retenção/imutabilidade comprovada.
