# Ensaio local de replicação e promoção do PostgreSQL (#98, #83)

**02/12/2026 — evidência de laboratório, não de alta disponibilidade em produção.**

A ERS do SafeMask pede disponibilidade de 99,5% fora da manutenção agendada
(RNF-013), backups diários automáticos com recuperação (RNF-014) e PostgreSQL
15+ com replicação para alta disponibilidade. A feature [#98](https://github.com/Safe-Mask/SafeMask/issues/98)
abrange backup, recuperação e alta disponibilidade; o épico
[#83](https://github.com/Safe-Mask/SafeMask/issues/83) abrange banco e
infraestrutura. Este ensaio cobre **replicação física e promoção controlada em
um cenário sintético**, não a totalidade desses itens.

## Reproduzir

Em Linux, com usuário não root e binários servidor/cliente PostgreSQL de mesma
versão disponíveis, executar na raiz do repositório:

```bash
python -m pip install -r backend/requirements-dev.txt
python scripts/ensaio_failover_postgresql.py --pg-bin /usr/lib/postgresql/16/bin
```

O ensaio reutiliza a semeadura e a validação de API de
`scripts/ensaio_backup_postgresql.py`. Só aceita a localização dos binários,
não URLs de banco nem caminhos de mídias. Cria dois clusters próprios em
loopback, portas distintas e uma pasta temporária privada; usa autenticação
SCRAM e credenciais efêmeras, sem carregar configuração ou credenciais reais.
Copia os pacotes do backend para o laboratório, sem pesos NER nem .env.
Não instala serviços, não executa deploy e não publica dados. Ao final normal
ou erro tratado, tenta parar ambos os clusters e remover a pasta temporária.
Uma interrupção forçada do próprio ensaio (como SIGKILL) pode impedir a
limpeza; qualquer processo remanescente deve ser tratado somente no ambiente
descartável do teste, nunca por comandos genéricos em um servidor real.

O resultado é JSON com contagens e tempos observados, sem conteúdo dos
documentos, dumps, senhas ou URLs. O comando retorna 0 se as validações e a
limpeza foram concluídas, ou 1 em caso de falha.

Para executar o teste pytest de integração, com opt-in explícito:

```bash
cd backend
SAFEMASK_TESTE_FAILOVER_POSTGRESQL=1 \
SAFEMASK_PG_BIN=/usr/lib/postgresql/16/bin \
python -m pytest tests/test_failover_postgresql.py -q
```

Sem o opt-in, só roda o teste de falha segura por binários ausentes.

## O que foi executado e observado

No laboratório PostgreSQL 16.2, em 02/12/2026:

| Etapa | Resultado |
| --- | --- |
| Semeadura primária | 1 documento fictício, 2 PDFs (original e censurado) |
| Cópia física e standby | `pg_basebackup` com WAL, replica em recuperação; `pg_stat_replication` confirmou streaming |
| Atividade após cópia física | API registrou novas ações; 3 → 6 linhas de auditoria |
| Espera do replay de WAL | LSN de replay alcançou o LSN de flush observado no primário |
| Comparação pré-virada | SHA-256 dos snapshots de 11 tabelas, 26 linhas, iguais; manifestos dos 2 PDFs também iguais após cópia offline separada |
| Promoção controlada | Primário encerrado antes da promoção; réplica saiu de recuperação e se tornou gravável |
| Nova API reconfigurada para réplica promovida | Login, download autorizado com bytes esperados, hash do original e acesso externo negado (404); auditoria 6 → 9 |
| Perda observada | Nenhuma nas linhas e arquivos comparados neste cenário |
| Tempos observados nesta rodada | Virada do banco: 0,208 s; conclusão da validação da API desde o início da virada: 1,552 s |
| Limpeza | Dois clusters encerrados; diretório temporário removido |

Os tempos variam com hardware e carga. Não são metas ou métricas de RTO/RPO
operacionais. Não houve medição sob carga concorrente, partição de rede ou
pane de um host; o primário foi parado de maneira controlada após replay.

## O que ainda falta para alta disponibilidade

O WAL replica o banco, **não o volume de PDFs nem os segredos da aplicação**.
Os PDFs deste ensaio foram copiados separadamente, com a API de escrita
parada. O Compose disponível ainda tem um banco, uma API e volume local;
não fornece redundância entre hosts de falha independentes. A promoção do
standby e a alteração da configuração da API foram manuais no laboratório.

Para o aceite operacional de #98/#83, definir e validar em infraestrutura
autorizada:

- Replicação e armazenamento de PDFs coerentes entre domínios de falha,
  proteção dos segredos, política de consistência, monitoramento de lag e
  de capacidade, backup externo protegido e restauração periódica.
- Política de failover, prevenção de split-brain (fencing), roteamento,
  recuperação de conexões da API, coordenação dos workers e failback.
- Testes de indisponibilidade real de host/rede, carga, acesso ao documento
  e gravações após virada; RPO/RTO aprovados e medidos; disponibilidade
  mensal observada em relação ao RNF-013.
- Rotina de backup em execução, destino e alertas autorizados (#118, #154,
  #156, #161). O ensaio não substitui o [guia de recuperação](../operacao/recuperacao-operacional.md).

**Recomendação:** manter #98 e #83 abertos. Esta evidência demonstra a
viabilidade técnica de uma parte da solução, não o SLA ou a configuração
da infraestrutura real.
