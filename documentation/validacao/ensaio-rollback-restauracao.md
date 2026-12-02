# Ensaio de rollback, smoke test e restauração (#160, #161)

**Data:** 01/12/2026 · **Referência:** main `0549447`.
**Evidência posterior:** [ensaio com PostgreSQL 16.2 e rollback de código funcional](ensaio-postgresql-rollback-restauracao.md) amplia o aceite de #120 e #160; as conclusões abaixo descrevem o exercício SQLite original.
**Escopo:** exercício de laboratório executado em três processos de
teste e um restauro separado, somente SQLite e PDFs fictícios. Não é
ensaio no servidor, Docker ou PostgreSQL, nem certificação de RPO/RTO.
Complementa [estratégia de rollback](../operacao/rollback-por-versao.md)
e [recuperação operacional](../operacao/recuperacao-operacional.md).

## 1. Preparação e limites

O código atual (`0549447`) e o anterior (`4f50bd1`) foram exportados
com `git archive` em duas pastas temporárias separadas. A diferença
entre os commits está em documentação e testes, não em código de
execução, telas ou schema. Portanto o ensaio prova um retorno entre
essas versões compatíveis, não uma migração reversa incompatível.

A base da API era um arquivo SQLite de laboratório e os PDFs ficavam
sob outra pasta temporária. O compilador JSONB→JSON já adotado nos
testes permitiu carregar o modelo no SQLite. Uma chave de assinatura
fictícia ficou no ambiente; nenhuma chave, senha, configuração real
ou arquivo foi copiado do servidor. O script existente
`app.tarefas.popular_demo` criou uma organização, uma equipe, três contas
fictícias e dois PDFs textuais processados pelo scanner local. Sem Gemini,
sem NER, sem OCR real de digitalizado e sem serviços externos.

Foi utilizado `fastapi.testclient.TestClient` contra a aplicação real
em processos Python distintos, com o mesmo banco e pasta após a saída
de cada processo. Não houve mudança de branch remota, deploy, reversão
de commit no GitHub ou publicação externa.

## 2. Smoke test executado em cada etapa

| Verificação | Atual | Anterior | Retorno à atual | Restauro |
| --- | --- | --- | --- | --- |
| API `GET /` | 200 | 200 | 200 | 200 |
| Login líder, supervisor e membro, conferindo cargo | 3/3 | 3/3 | 3/3 | 3/3 |
| Listagem com os mesmos documentos e IDs | 2/2 | 2/2 | 2/2 | 2/2 |
| Original do líder; SHA-256 igual ao hash armazenado | OK | OK | OK | OK |
| Censurados do membro; hashes iguais às referências | OK | OK | OK | OK |
| Original do membro recusado (403) | OK | OK | OK | OK |
| Parcial membro permitida nível 1, recusada nível 2 | OK | OK | OK | OK |
| Parcial supervisor, níveis 1 e 2 | OK | OK | OK | OK |
| Auditoria líder/supervisor permitida, membro recusado | OK | OK | OK | OK |
| Eventos acumulados após operações | 15 | 28 | 41 | 54 |

Os originais e censurados tiveram identificadores e SHA-256 comparados
fora da API pelo ensaio. Esta verificação externa **não comprova** que
a aplicação rejeita automaticamente arquivos alterados (#280).
As novas operações acrescentaram eventos sob a trilha existente.

## 3. Ensaio de recuperação executado

Após encerrar o último processo da versão atual, foi feita cópia
coordenada do arquivo SQLite com a API de backup do próprio SQLite e
uma cópia compactada da pasta de arquivos. A cópia recebeu um manifesto
SHA-256 do banco e arquivo compactado. Os dois hashes foram verificados
antes do restauro, e o banco e os uploads foram recuperados em uma
nova pasta vazia. Nenhuma semeadura foi executada no destino.

O segredo JWT fictício foi fornecido separadamente pelo ambiente.
A senha de laboratório necessária apenas ao ensaio foi armazenada
temporariamente fora do artefato de backup e não foi registrada nesta
documentação.

| Item antes de reiniciar a cópia recuperada | Origem | Restaurado |
| --- | ---: | ---: |
| Organizações | 1 | 1 |
| Usuários | 3 | 3 |
| Equipes | 1 | 1 |
| Vínculos usuário/equipe | 3 | 3 |
| Documentos | 2 | 2 |
| Registros de dados sensíveis (achados fictícios) | 9 | 9 |
| Eventos de auditoria | 41 | 41 |
| Arquivos na pasta de dados | 7 | 7 |

Resultados:

- Manifesto SHA-256 do backup confirmado.
- `PRAGMA integrity_check`: `ok` nos dois bancos.
- Os sete arquivos restaurados tiveram nomes relativos e hashes
  idênticos aos arquivos de origem.
- A cópia restaurada passou pelos mesmos testes de acesso,
  login e downloads sem recriar a massa. Os novos eventos de auditoria
  elevaram a contagem a 54.
- Não houve perda observada dos registros e arquivos comparados no
  laboratório. Não mensuramos RPO ou RTO operacionais.

## 4. Roteiro para reprodução controlada

1. Criar um diretório temporário, exportar os dois SHAs e usar somente
   as dependências de teste; configurar database SQLite, pasta de uploads
   e chave de assinatura fictícia explícitas. Não carregar `.env` real.
2. Na versão atual, inicializar o schema e semear dados com
   `app.tarefas.popular_demo`. Registrar contagens, identificadores,
   versões e hashes em manifesto local restrito, sem dados sensíveis.
3. Usar TestClient ou chamadas para API de laboratório para executar
   o checklist da seção 2. Encerrar o processo ao terminar.
4. Repetir com o código anterior, apontando para a mesma cópia fictícia,
   sem semear novamente; retornar à versão atual e repetir. Confirmar
   que não houve mudanças de schema entre versões antes de compartilhar
   a base. Para versões incompatíveis, usar o caso B do runbook.
5. Com todos os processos de laboratório encerrados, usar
   `sqlite3.Connection.backup` para copiar o banco e arquivar a pasta
   de arquivos; comparar hashes e contagens antes do próximo boot.
   Restaurar somente a própria cópia verificada para pasta nova;
   não sobrescrever nenhuma base existente.
6. Testar a cópia restaurada, sem semeadura. Conferir separadamente
   originais, censurados e permissões, e guardar evidências sem chaves,
   PDFs reais, caminhos internos da produção ou conteúdo sensível.

Se qualquer verificação falhar, registrar a discrepância, interromper
o ensaio, preservar a cópia anterior e não usar o resultado para
autorizar uma mudança operacional.

## 5. Aceite e pendências

- [#160](https://github.com/Safe-Mask/SafeMask/issues/160): simulação
  local e smoke test de duas releases compatíveis executados.
  Resta reproduzir a troca no Compose/servidor de laboratório,
  incluindo telas, versão com mudança funcional, testes de falha,
  upload digitalizado e monitoramento. Aceite parcial.
- [#161](https://github.com/Safe-Mask/SafeMask/issues/161) / #120:
  recuperação isolada de banco e arquivos SQLite comprovada uma vez;
  o fluxo PostgreSQL, volumes, disponibilidade e periodicidade não
  foram validados. Manter pendentes até exercício real autorizado.
- #121 / #100: o ensaio não comprova publicação/rollback de
  infraestrutura, nem disponibilidade em produção.
- #154, #156, #157, #159: rotina automatizada de backup, alerta,
  retenção e expurgo não criados nem ativados.
- #284 e #280: a autorização de downloads e comparação externa de
  hash não provam remoção efetiva de dados nem verificação automática
  de integridade; manter suas validações próprias.

Para o próximo exercício, preencher os resultados do
[runbook PostgreSQL/Compose](../operacao/recuperacao-operacional.md).
Docker e ferramentas PostgreSQL não estavam disponíveis neste
ambiente, e não foi solicitada autorização de acesso ao servidor.
