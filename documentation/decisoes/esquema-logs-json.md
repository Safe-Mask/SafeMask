# Definição do esquema JSON de logs (#146)

**Referência:** contrato proposto em main `4f50bd1`, 01/12/2026.
**Implementação local:** integração dos emissores de auditoria e dos
logs técnicos próprios do backend, sem ativação de coletor ou política de
retenção em servidor.
Relacionadas: #93, #114 (padronização), #151 (integração), #119 (retenção).

## Situação atual

A função `registrar` em `backend/app/core/audit.py` persiste eventos em
`log_auditoria` (`backend/app/models/log_auditoria.py`): identificador, ator,
ação, horário, IP, referências de documento/equipe/cargo/alvo, resultado e
detalhe. As rotas de consulta e CSV aplicam as permissões de supervisor/líder
nas suas equipes; o JSON atual de `GET /auditoria` é uma representação para a
interface que inclui nomes. O canal `safemask.audit.json` emite este
contrato exclusivamente para eventos da trilha e erros do próprio registro.
O canal `safemask.operacional.json` emite os eventos técnicos produzidos
explicitamente pelo backend e scanner próprios do SafeMask.

O contrato abaixo descreve a saída estruturada dos dois canais, não o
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

## Integração local da auditoria (#151)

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
conteúdos privados.

## Integração dos logs técnicos próprios (#114)

`app.core.logs_operacionais.emitir_operacional` usa uma tabela fechada de
pares ação/resultado com nível e motivo fixos. Não recebe mensagem livre,
exceção, argumentos de SQL, valores de configuração ou payloads. IDs de
documento aceitam somente inteiros positivos, e duração somente inteiros não
negativos; campos indisponíveis ficam nulos. Ações/resultados desconhecidos
são descartados. O handler dedicado em stderr rejeita registros não emitidos
pela função, inclusive registros propagados de loggers descendentes; o canal
não propaga ao root. Isso evita misturar mensagens acidentais com os eventos
estruturados, mas não é uma barreira contra código arbitrário executado no
mesmo processo.

Os pontos convertidos são os logs próprios em `backend/app` e
`backend/scanner`: inicialização/configuração, fallback de autorização, envio
de e-mail, validação/scan/OCR/geração de PDF, consulta lenta, migração de
organização legada, fila e retenções. Uma ação de início (por exemplo,
`iniciar_scan`) descreve somente a etapa iniciada, não o sucesso de toda a
operação; `consulta_lenta` é uma consulta concluída, com WARNING e duração.
Eventos de PDF, liberação de trava e descensura usam o ID do documento quando
disponível, sem nomes, caminhos, hashes ou conteúdo. O scanner não altera mais
o logger raiz ao ser importado.

Não são emitidas contagens de dados sensíveis, valores de configuração,
texto de SQL nem data/contagem do expurgo nessa saída de esquema v1. A CLI de
expurgo continua a mostrar sua contagem e política no terminal. O diagnóstico
de valores específicos deve ser feito em ambiente restrito; não se deve
ampliar o schema para carregar texto arbitrário. Não houve alteração da
política, transações ou agendamento das retenções, nem mudança no canal de
auditoria e na autorização.

Este escopo **não intercepta nem padroniza logs do Uvicorn, bibliotecas,
infraestrutura, console do navegador, stdout de CLIs administrativas, ou saídas externas de
ferramentas**. Em particular, logs de acesso do servidor podem conter URL
ou query string e precisam de política independente antes de ingestão em
coletor. A CLI de popular dados demo imprime credencial para entrega manual;
não encaminhar sua saída a coletor compartilhado. Não ativar novos coletores
nem afirmar que todo stderr/stdout do processo esteja em JSON ou isento de
dados pessoais. Os IDs dos eventos próprios ainda podem identificar pessoas
indiretamente, e requerem acesso restrito. Coleta, rotação, retenção dos logs
técnicos e validação em produção não fazem parte desta implementação.

Validação local com dados exclusivamente fictícios:
`cd backend && python -m pytest -q tests/test_logs_operacionais.py tests/test_logs_estruturados.py`.
Os testes capturam o handler real, exercitam scan de PDF, listener SQL,
fila, e-mail (transporte externo substituído), parser (falha controlada),
configurações inválidas, rejeição de eventos desconhecidos, tentativa de
misturar linha não autorizada e indisponibilidade do coletor. A auditoria
persistida e a emissão após commit são testadas separadamente.
