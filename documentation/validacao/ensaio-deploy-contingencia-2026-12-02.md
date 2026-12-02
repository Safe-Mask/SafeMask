# Validação de publicação controlada e retorno entre versões — 02/12/2026

**Escopo:** #100 e #85. Base publicada `ff83ca1`; revisão candidata
local da rodada anterior (checkpoint com as mudanças de máscara, logs, backup
e expurgo). A validação não publicou nem reverteu o repositório remoto.

## Guarda do SHA da main

Em repositórios Git descartáveis locais, sem acesso ao GitHub durante o
ensaio do script, executou-se `scripts/validar_sha_deploy.sh`:

| Cenário | Resultado |
| --- | --- |
| SHA candidato corresponde ao topo de main | `deploy=true` |
| Outro commit passa a ser o topo de main | SHA antigo retorna `deploy=false` |
| Novo SHA aprovado e checkout correspondente | `deploy=true` |
| SHA inválido ou repositório remoto indisponível | Falha, sem autorizar publicação |

O workflow usa o SHA exato do CI de push bem-sucedido da própria main;
não recebe artefatos de PR ou fork. A guarda consulta o topo da main
antes do deploy. Não é um lock global da publicação: um push durante o
build e deploys independentes de integrações externas não são controlados
pelo script.

## Retorno funcional com banco PostgreSQL real

Um cluster PostgreSQL 16.2 descartável manteve banco e pasta de arquivos
fictícios. A sequência foi versão publicada → candidata → publicada →
candidata, com inicialização da API e smoke tests de cada versão.
Nenhum schema ou arquivo de produção foi acessado.

| Etapa | Logins e vínculos | PDFs e hashes | Tabelas | Eventos de auditoria |
| --- | --- | --- | ---: | ---: |
| Publicada inicial | 3/3 | 2/2 | 11 | 15 |
| Candidata | 3/3 | 2/2 | 11 | 28 |
| Retorno à publicada | 3/3 | 2/2 | 11 | 41 |
| Reaplicação candidata | 3/3 | 2/2 | 11 | 54 |

O fingerprint do schema permaneceu idêntico nas quatro etapas.
Os dois documentos conservaram IDs, bytes originais e censurados e os
hashes; verificou-se renderização de PDF, recusa de original ao membro
(403), acesso parcial autorizado (200) e recusa de parcial não autorizado
(403). O cluster foi encerrado após a validação. O ensaio prova
compatibilidade **deste par de revisões e destas amostras**; não é prova
de rollback para schema incompatível, restauração de ambiente publicado,
ausência de perda de dados em qualquer incidente ou proteção de todo PDF.

**Segurança do retorno:** a versão anterior pode reintroduzir uma
vulnerabilidade já corrigida, mesmo se os dados forem compatíveis.
Não voltar a uma release com vulnerabilidade conhecida sem mitigar ou
isolar o fluxo afetado; suspender as entregas inseguras até homologação.
Não promover a cópia de laboratório para produção.

## Situação das issues

As entregas relacionadas #121, #162, #160, #221, #194, #218, #223, #224
e #225 constam encerradas no GitHub em 02/12/2026. #100 e #85 permanecem
abertas. A publicação anterior `ff83ca1` teve CI e Vercel bem-sucedidos,
mas independentes. A nova guarda depende da publicação da candidata para
ser validada na plataforma. Depois de autorização:

1. Conferir que CI, incluindo os novos ensaios PostgreSQL isolados,
   completa para o SHA exato que será publicado.
2. Verificar o workflow Vercel acionado pelo CI e o SHA da release;
   verificar separadamente a publicação do backend.
3. Revisar com o responsável se deploy Git direto do Vercel, Render ou
   outras rotas podem contornar o gate; configurar sem introduzir parada
   não autorizada.
4. Homologar a configuração real e o procedimento de retorno autorizado
   sem restaurar dados de produção em um teste.

A [estratégia de rollback](../operacao/rollback-por-versao.md) e o
[runbook de recuperação](../operacao/recuperacao-operacional.md) descrevem
o procedimento e os critérios de escalonamento. Não fechar #100 e #85
somente com evidências locais.
