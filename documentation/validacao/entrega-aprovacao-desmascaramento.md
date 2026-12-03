# Validação da entrega de aprovação adicional (#108, #133, #136)

Base: `66a85d0322f5e46df5b06101bf8c8e69fc67b6be` (02/12/2026,
Brasília). Entrega limitada ao fluxo adicional de aprovação, endpoints,
trilha de decisões, interface, migration e testes. Esta entrega não
integra Gemini, integridade de artefatos, cifragem de armazenamento,
correção de PDFs híbridos nem uma exceção acima da matriz RBAC.

## Escopo e aceite técnico

- #133: criação, listagem e decisão de pedidos autenticadas, com versão
  e motivos controlados; escopo de equipe e organização revalidado.
- #136: outro líder vigente da equipe decide; negação, revogação,
  expiração e invalidação de vínculo; decisão e auditoria transacionais.
- #108: com a condição adicional ativada, o botão e a entrega de
  original/parcial exigem aprovação vigente, sem ampliar a matriz RBAC.
  A condição é **opt-in e desativada por padrão**, preservando instalações
  atuais. Prazos iniciais de 24h/60min, habilitação e política definitiva
  dependem da equipe e não foram alterados em ambiente real.

## Evidências

- 862 testes backend aprovados, quatro skips previstos, sem falhas,
  incluindo opt-ins de backup, failover e expurgo PostgreSQL.
- 8 testes de interface Chromium aprovados, nas telas legadas e no
  fluxo de dois líderes e supervisor, com condição ativada e desativada.
- Regressões de versão de migration, cargo obsoleto antes da revalidação
  e bloqueio durante materialização: falharam antes da correção e
  passaram depois; conjunto focal de 25 testes aprovado.
- Ensaio PostgreSQL 16.2 com base 008, dois documentos fictícios,
  atualização à migration 009 e reinício: documentos preservados,
  histórico de migrations correto e tabela de solicitações vazia.
- Ruff e verificação do diff aprovados.

Detalhes da API e configuração: [aprovação de desmascaramento](../api/aprovacao-desmascaramento.md).
A migration de integridade futura deverá ser acrescentada _depois_ de
009_aprovacoes_desmascaramento; o executor verifica prefixos e rollback
de código isolado pode não aceitar o schema atualizado. Fazer backup
prévio e validar recuperação antes de qualquer deploy. Docker Compose
não foi executado localmente; CI precisa ser confirmado após publicação.
Sem acesso a dados reais ou implantação nesta validação.
