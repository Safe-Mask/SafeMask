# Rodada de homologação de 15 issues — 02/12/2026

**Base publicada:** `ff83ca1b43927d3e99718d32b363b9c35d43b105`.
A consulta ao GitHub no início da rodada confirmou 41 issues abertas e
o fetch da main confirmou o SHA da base. Esta é uma revisão local para
preparar publicação, não uma alteração das issues, dos serviços remotos
ou dos ambientes de dados reais.

## Matriz de aceite

| Issue | O que foi preparado e verificado | Recomendação de aceite |
| --- | --- | --- |
| #82 | Dashboard e relatórios entregues; interface em Chromium; tickets associados encerrados | Candidata após revisão |
| #92 | Schema, migrations, índices e ensaio PostgreSQL com 30 mil documentos e 90 mil eventos | Candidata; não é SLA de concorrência |
| #128 | Máscara RF-019 `**@**`; regressão de sobreposição impede reexposição de caracteres em PDF e prévia, com máscara de telefone independente preservada | Candidata após revisão |
| #114 | Logs próprios de backend/scanner em JSON v1 sem conteúdo livre; #146/#151 encerradas; auditoria preservada | Candidata; não abrange logs de terceiros |
| #145 | Comando protegido com agendamento configurável, exemplo systemd/cron, simulação padrão e execução real em cluster descartável | Candidata de implementação, sem ativação de produção |
| #112 | Lixeira já entregue em #144; expurgo de vencidos, retry e referências compartilhadas; guardas e auditoria | Candidata de implementação, política real opt-in |
| #96 | Listagem/detalhe (#204), upload/lote, lixeira, restauração e expurgo opt-in com evidência | Candidata de implementação, sem afirmação de descarte de backups |
| #156 | Monitor da última tentativa/idade, falhas, journal local, monitor passivo e modelos de serviços | Aguardar alerta recebido pelo responsável e rotina autorizada |
| #161 | Restauração integral automatizada em PostgreSQL e configuração de periodicidade em laboratório; novo gate de CI | Aguardar ativação e observação do agendamento periódico |
| #154 | Backup coordenado e restauração real em laboratório; modelo diário exige adaptador para pausa verificável dos escritores | Aguardar adaptador/site, janela e execução homologada |
| #118 | Mesma rotina diária preparada sem confirmação de pausa embutida | Aguardar #154 e #156 em operação autorizada |
| #98 | Streaming replication, promoção controlada e reconexão da API em laboratório; cópia dos PDFs separada | Manter aberta: HA de banco, API, mídia, monitoramento e SLA operacional |
| #83 | Ensaio de banco/redundância e #92; recuperação e HA ainda condicionadas | Manter aberta até conclusão do escopo de infraestrutura |
| #100 | Guarda do SHA testada com Git local, CI ampliado, rollback entre versões com PG e arquivos preservados | Verificar execução do novo pipeline e configurações externas |
| #85 | Integração de deploy e runbook, filhas já encerradas; #100 ainda depende de homologação | Manter aberta até validação do deploy/rollback e do escopo do épico |

Para considerar uma issue de implementação pronta, as mudanças devem
ser revisadas, passar nos testes integrados, entrar na main e ter o CI
confirmado. As rotinas de retenção e backup real dependem de aprovação
do responsável operacional, destinos, prazos e permissões; modelos
`.example` não são serviços instalados. Não habilitar exclusão automática
para fechar um cartão.

## Evidências adicionais

- [Triagem e performance após a publicação anterior](pendencias-pos-entrega.md).
- [Backup e monitoramento](../operacao/recuperacao-operacional.md).
- [Expurgo e scheduler PostgreSQL](../operacao/expurgo-documentos.md).
- [Ensaio de replicação e promoção](ensaio-failover-postgresql.md).
- [Guarda de deploy e rollback](ensaio-deploy-contingencia-2026-12-02.md).
- [Máscaras e mapeamento](tarjas-e-email-rf019.md).
- [Logs operacionais](../decisoes/esquema-logs-json.md).

A configuração versionada de demonstração tem um banco, uma API e
volumes locais. O `render.yaml` versionado não demonstra por si só a
configuração de disco persistente, monitoramento, escritores ou serviços
externos em uma conta real. Não se inferiu a topologia efetiva, nem foram
consultados segredos de produção. O responsável deve confirmar tudo isso
antes de habilitar a rotina real. Não foi observado o SLA de disponibilidade
de 99,5% da ERS (RNF-013).

## Validação final integrada

- Backend: **845 aprovados, 4 ignorados previstos, 0 falhas, 0 erros**
  no ambiente de testes com os três ensaios PostgreSQL habilitados.
- Dos 845, **32** testes cobrem os módulos de backup/monitoramento,
  expurgo PostgreSQL e failover, incluindo os ensaios reais opt-in.
- Chromium/Playwright: **6 aprovados**, sem falhas.
- Ruff (app, scanner, testes, interface e scripts) e diff-check: sem erros.
- Revisão independente encontrou uma regressão de sobreposição de
  telefone/e-mail; ela foi corrigida antes da suíte integrada. Os
  testes textuais, digitalizados e de prévia verificam que os caracteres
  protegidos não reaparecem; não prometem cobertura de PDFs arbitrários.
- Novo job `operacao_postgresql` no CI exige os ensaios sintéticos em
  PostgreSQL 16. A validação local foi executada; o job remoto ainda
  depende de publicação da candidata.
- A main foi consultada novamente: continua em `ff83ca1`; nenhum commit,
  push, baixa de issue, instalação de serviço, agendamento real,
  exclusão real ou operação de produção foi efetuado.

**Resumo:** sete candidatas de implementação (#82, #92, #128, #114,
#145, #112, #96), duas condicionadas à rotina autorizada/alerta e
periodicidade (#156, #161); seis dependentes da configuração operacional
ou do pipeline publicado (#154, #118, #98, #83, #100, #85).
As 15 foram consideradas, sem prometer fechar critérios não comprovados.
