# Validação local do backlog — 01/12/2026

Referência: `main @ 4f50bd1`. Esta entrega complementa a revisão documental
(#281, #278, #158, #162, #122 e #101). Foram analisadas issues abertas no
GitHub, incluindo itens importados do Azure DevOps que constavam como Done.
Esse estado histórico não é suficiente para comprovar o aceite atual.

## Escopo e ambiente

- Apenas documentação e testes; nenhuma mudança no código de execução,
  banco publicado, configuração do servidor, integrações ou deploy.
- Suíte local com Python, pytest, SQLite temporário, autenticação de teste,
  e-mails e PDFs fictícios, usando o isolamento de `backend/tests/conftest.py`.
  Sem Gemini, sem envio de mensagens, sem credenciais de produção.
- Suíte original: **645 passaram, 4 foram ignorados**, nenhuma falha.
  Suíte consolidada com os sete novos casos: **652 passaram, 4 foram
  ignorados, nenhuma falha** (59,80 s). Ruff passou no novo arquivo de testes.
  Motivo dos quatro skips: telas que não utilizam o componente de avisos.
- PostgreSQL, Docker, servidor publicado e OCR real em português não foram
  validados nesta rodada. Não interpretar teste local como aceite de produção.

## Entregas candidatas à revisão de aceite

| Issue | Evidência | Avaliação |
| --- | --- | --- |
| [#146](https://github.com/Safe-Mask/SafeMask/issues/146) Definir esquema JSON de logs | [Contrato v1](../decisoes/esquema-logs-json.md), dois exemplos válidos e quatro entradas inválidas rejeitadas por JSON Schema | Entrega documental pronta. Emissão em execução continua em #151. |
| [#164](https://github.com/Safe-Mask/SafeMask/issues/164) Autenticação | Login existente; suítes `test_sessao_e_cargo`, `test_sessao_token_e_limite` e `test_autorizacao` passaram | Candidata ao aceite da funcionalidade de login, não de toda a gestão de identidade. |
| [#188](https://github.com/Safe-Mask/SafeMask/issues/188) Tabela de perfis | Tabela `cargo` e níveis membro, supervisor e líder; novo teste de schema | Candidata ao aceite: perfil de acesso é representado por cargo vinculado à equipe. |
| [#189](https://github.com/Safe-Mask/SafeMask/issues/189) Relações dos usuários | FKs de `usuario_equipe`, unicidade de usuário/equipe e dois cargos distintos para o mesmo usuário; testes de isolamento e alteração de cargo | Candidata ao aceite dos vínculos de usuários, equipes, cargos e organização atualmente modelados. |

## Evidências complementares — não encerrar automaticamente

| Issue | Verificado | Pendência para aceite |
| --- | --- | --- |
| [#150](https://github.com/Safe-Mask/SafeMask/issues/150) CSV por período | `GET /auditoria/exportar` respeita limites inclusivos, ordem, escopo da equipe e intervalo inválido. | Confirmar se o CSV de auditoria satisfaz o relatório analítico do backlog pai; relatório executivo/indicadores não foi validado. |
| [#113](https://github.com/Safe-Mask/SafeMask/issues/113) Documentos recentes e risco | Overview retorna até oito documentos em ordem decrescente de data, com nível, equipe e métrica de nível alto; documentos de outra organização não aparecem. | Nível cadastrado não comprova risco real; verificar interface e conceito de risco. |
| [#147](https://github.com/Safe-Mask/SafeMask/issues/147) Destaque de documentos de maior risco | Contagem de nível 4 ou superior e nível nos documentos recentes. | Validar destaque visual e distinguir nível de segurança de estado de censura; não demonstrada priorização por risco. |
| [#235](https://github.com/Safe-Mask/SafeMask/issues/235) RBAC/times | Testes de matriz de acesso, cargos, membros e isolamento de organizações passaram. | Issue sem descrição de aceite; confirmar escopo com a equipe. |
| [#187](https://github.com/Safe-Mask/SafeMask/issues/187) Tabelas de grupos | Tabela equipe e vínculo usuário/equipe/cargo comprovados. | A descrição menciona também categorias; não se identificou tabela separada de categoria no modelo atual. |
| [#213](https://github.com/Safe-Mask/SafeMask/issues/213) Índices de consultas | Modelos declaram índices em identificadores e referências. | Medir consultas críticas no PostgreSQL com volume representativo e planos de execução. |
| [#212](https://github.com/Safe-Mask/SafeMask/issues/212) Migrações versionadas | Migrações de organização no boot possuem testes aprovados; criação e atualização incremental de schema existentes. | Não foi demonstrado histórico de versões/migrations com upgrade e downgrade controlados. |
| [#205](https://github.com/Safe-Mask/SafeMask/issues/205) Listagem com filtros | Auditoria possui filtros por equipe, documento, ação e período. | Confirmar recurso de listagem esperado pelo backlog pai; listagem de documentos não oferece todos esses filtros. |
| [#284](https://github.com/Safe-Mask/SafeMask/issues/284) Remoção efetiva em PDF | Testes sintéticos textuais por cargo, PDF imagem com posições OCR simuladas e recusa quando nenhuma caixa é válida. | **Manter aberta:** cobertura incompleta identificada em teste adicional; OCR real e Gemini pendentes. |

## Pendência de segurança — #284

A validação adicional, realizada exclusivamente com dados fictícios, identificou
uma situação em que a cobertura de dados protegidos pode ficar incompleta.
A ausência de camada de texto, isoladamente, não comprova a remoção efetiva.

Não houve correção do código nesta revisão, nem investigação do servidor
publicado ou de eventual exposição de dados reais. O diagnóstico detalhado
deve ser compartilhado somente em canal restrito da equipe até a mitigação.

Aceite futuro: rejeitar de modo seguro resultados cuja cobertura integral
não pôde ser comprovada; acrescentar testes de regressão de mapeamento e
renderização por cargo; validar OCR real e achados Gemini apenas com dados
fictícios, conforme o [guia de utilização](../decisoes/uso-seguro-gemini.md).
A issue #284 permanece aberta até que esses critérios sejam comprovados.

## Reprodução da suíte

Em uma cópia local isolada, com as dependências de desenvolvimento
instaladas no ambiente virtual, a partir de `backend/`:

```bash
lab="$(mktemp -d)"
TMPDIR="$lab" SAFEMASK_PASTA_UPLOADS="$lab/uploads" ENVIRONMENT=test \
  SECRET_KEY=chave-ficticia-exclusiva-suite python -m pytest -q
python -m ruff check tests/test_validacao_backlog.py
```

Os novos casos estão em
[`backend/tests/test_validacao_backlog.py`](../../backend/tests/test_validacao_backlog.py).
Nunca usar arquivos reais ou configuração de produção para reproduzir
os ensaios. A revisão da equipe precede qualquer commit, publicação
ou encerramento das issues.

## Validação complementar

A rodada seguinte acrescentou [evidências de RBAC e equipes](rbac-perfis-e-equipes.md),
[planos e medição local de índices](indices-e-consultas.md) e
[ensaio de rollback/restauro de versões compatíveis](ensaio-rollback-restauracao.md).
As conclusões de cada relatório são limitadas aos laboratórios executados.

## Complemento de segurança (02/12/2026)

A rodada posterior, baseada em `ff83ca1`, corrige parte das falhas de
mapeamento e da reutilização de versões parciais não verificadas, além de
implementar o RF-019 (#128). Consulte a
[validação local e limitações](tarjas-e-email-rf019.md). O aceite integral
da issue #284 continua pendente e não deve ser inferido desta evidência.
