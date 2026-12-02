# Expurgo de documentos após prazo de retenção (#145)

## Antes de ativar

A lixeira (#144) continua opcional. Sem configuração de
`SAFEMASK_RETENCAO_DOCUMENTOS_DIAS`, a política anterior de exclusão
definitiva permanece. O expurgo de lixeira não tem prazo inventado: RN-006
do SRS prevê 30 dias na lixeira; para uma instalação que aprove essa
política, configurar explicitamente `SAFEMASK_RETENCAO_DOCUMENTOS_DIAS=30`.
Nenhum valor é ativado pelo código. A data de vencimento já persistida
no momento do arquivamento nunca é recalculada por este expurgo.

Confirmar antes da aplicação:

- Política aprovada, prazo, equipes e responsável pela operação.
- Não há retenção legal, investigação, preservação obrigatória ou outro
  impedimento. Esta entrega não implementa suspensão individual de descarte:
  se houver impedimento, **não habilitar o expurgo**.
- Backup consistente e recuperação ensaiada do banco e do volume de PDFs.
  O comando não elimina backups, não promete exclusão de cópias já
  baixadas e não substitui política de rotação.
- Mesmo banco, volume montado e ambiente privado da API; somente
  instâncias atualizadas, sem alterações diretas no banco/disco durante
  a operação. Usar conta de serviço autorizada, com acesso restrito,
  e um ID de usuário líder real. Não criar ator fictício de auditoria.
- Em ambiente isolado, conferir as contagens da simulação e revisar
  registros/links/arquivos legados inconsistentes. Nunca testar aplicando
  em documentos reais.

## Simular (padrão)

De dentro de backend, usando o ambiente privado aprovado:

```bash
python -m app.tarefas.expurgar_documentos --operador-id ID_LIDER
```

Não grava eventos, banco nem arquivos. Informa contagens agregadas:
elegíveis, selecionados (por padrão até 100, ordenados por prazo),
referências inválidas/ausentes e falhas. O escopo é exclusivamente
as equipes atualmente lideradas pelo operador na sua organização.
Considera inativos com as duas datas válidas, prazo menor ou igual ao
instante UTC e estado terminal concluído ou erro. Inativos antigos sem
prazo e processamento pendente não são elegíveis.

O relatório não aprova execução; a seleção pode mudar. Resolver
pendências, conferir novamente o volume e revisar a simulação antes
de aplicar.

## Aplicar (somente após autorização operacional)

O comando definitivo exige simultaneamente uma política válida,
`SAFEMASK_EXPURGO_DOCUMENTOS=true`, `SAFEMASK_PASTA_UPLOADS` explicitamente
apontando para o volume aprovado, e a opção `--executar`.

```bash
python -m app.tarefas.expurgar_documentos --operador-id ID_LIDER --limite 100 --executar
```

Exemplo para documentação; **não foi executado em produção**. Para
interromper expurgos futuros retirar a variável de habilitação do
ambiente do comando. Registros expirados permanecem ocultos.

O serviço revalida seleção, prazo, usuário/equipe, configuração, status,
referência por SHA-256 e travas de documento/armazenamento imediatamente
antes da operação. Não utiliza hash para inferir que PDF legado é
íntegro: esta é política de retenção, não a implementação de #280.
Os arquivos somente saem quando não existem outras referências (inclusive
inativas e de outras organizações). Nomes são restritos aos formatos
reconhecidos da aplicação; não remove links simbólicos, diretórios,
arquivos com apenas o prefixo igual ou caminhos externos.

**Comportamento em falha:** a autorização de início fica registrada
antes de remover qualquer arquivo. O documento continua inativo e vencido
até os arquivos elegíveis terem sido removidos (ou preservados por
referência compartilhada). A exclusão do registro/achados e o evento
final de sucesso são confirmados juntos. Se ocorrer falha no disco,
trava, banco ou auditoria, o item não recebe sucesso final; a linha
inativa permite retry. Se o banco falhar após remoção parcial ou total,
não há restauração automática de bytes. Conferir a auditoria de início
e retomar o expurgo após corrigir a causa. Registro vencido sem arquivos
na primeira tentativa, hash inválido ou caminho externo exige revisão;
arquivo já removido em tentativa iniciada registrada é idempotente.

O relatório de execução separa documentos excluídos, arquivos removidos,
compartilhados preservados, ocupados, inválidos, ignorados e falhas.
Eventos `iniciar_expurgo_documento` representam início autorizado,
`expurgar_documento` distingue resultado final e erro. Eventos anteriores
sobrevivem sem FK ao documento removido; o identificador numérico do
registro está no detalhe restrito do início/fim. Nenhum nome de documento,
conteúdo, caminho ou credencial vai para o relatório/leitura de cron.
Saída 0 = operação sem pendência reportada; 1 = falha/ocupação/inválido/
interrupção a revisar; 2 = configuração ou operador inválido. Se limite
atingido, repetir a simulação; itens bloqueados persistem e podem exigir
tratamento para não impedir lotes posteriores.

## Agendamento opcional e inativo (#112 / #96)

Exemplos versionados, **não instalados nem habilitados**:

- [crontab.example](../../scripts/expurgo/crontab.example): todas as entradas
  comentadas, sem alteração do crontab atual.
- [safemask-expurgo-documentos.service.example](../../scripts/expurgo/safemask-expurgo-documentos.service.example):
  unidade `oneshot` de **simulação**, não executa a API.
- [safemask-expurgo-documentos.timer.example](../../scripts/expurgo/safemask-expurgo-documentos.timer.example):
  janela diária de exemplo às 03:00 UTC, sem execução compensatória
  após indisponibilidade (`Persistent=false`).
- [expurgo-documentos.env.example](../../scripts/expurgo/expurgo-documentos.env.example):
  exemplo integralmente comentado, sem credenciais.

O modo `--agendado` exige `SAFEMASK_EXPURGO_AGENDADO=true`,
`SAFEMASK_EXPURGO_OPERADOR_ID` como ID numérico positivo de um líder
autorizado e pasta `SAFEMASK_PASTA_UPLOADS` absoluta. O operador deve
pertencer à organização e liderar equipes no instante do expurgo.
Se o ID explícito na CLI divergir do ID configurado, o comando recusa.
Sem `--executar`, o resultado permanece simulação mesmo se a variável
`SAFEMASK_EXPURGO_DOCUMENTOS` estiver habilitada.

Antes de instalar, revisar a janela e seu fuso, os caminhos absolutos
do ambiente virtual/backend/volume, as permissões de leitura e escrita
da conta de serviço e a configuração privada do banco. A unidade
sugere proteção do sistema de arquivos e só libera escrita no volume
indicado; adaptar os caminhos à instalação. Guardar o ambiente privado
fora do repositório e com acesso restrito. Primeiro testar a própria
unidade sem `--executar` em ambiente isolado. A aplicação definitiva
exige revisão separada do comando, da política de retenção, do volume,
da equipe e das duas guardas (agendada e destrutiva), além do argumento
explícito `--executar`. Monitorar agregados, código de saída e auditoria;
não encadear outras exclusões.

**Nenhum timer ou cron é ativado pela API, Compose, migração ou boot.**
Parar/desabilitar o agendamento impede novos disparos; retirar a guarda
agendada ou a habilitação de execução impede novas aplicações, não
interrompe uma exclusão já em andamento. Tratar erros e assegurar backup
antes da retomada. O expurgo de auditoria tem política independente:
se um início de expurgo documental falho já tiver saído da auditoria,
a tentativa não pode comprovar remoção anterior; revisar manualmente em
vez de ignorar uma referência ausente.

## Validação em laboratório PostgreSQL

Há testes unitários/CLI com SQLite em processo único e ensaio de
integração com PostgreSQL real, usando exclusivamente PDFs e duas
organizações fictícias. O ensaio cria um cluster temporário novo no
loopback, senha efêmera, banco e volume próprios, sem receber DSN ou
caminho de uploads e sem ler o ambiente da instalação. Os argumentos
da simulação são extraídos do `ExecStart` da unidade de exemplo.

A partir do diretório `backend`, com dependências e binários PostgreSQL
server/client instalados, executar (como usuário comum, não root):

```bash
SAFEMASK_TESTE_EXPURGO_POSTGRESQL=1 SAFEMASK_PG_BIN="$(pg_config --bindir)" \
  python -m pytest -q tests/test_expurgo_postgresql.py
```

A integração verifica as guardas, simulação sem alteração do banco ou
dos bytes, concorrência com locks de documento e armazenamento reais,
preservação de referência compartilhada de outra organização, registros
não vencidos/legados/fora de escopo, eventos de início e fim e repetição
idempotente. Também pode ser invocada diretamente com
`python scripts/ensaio_expurgo_postgresql.py --pg-bin DIRETORIO_BINARIOS`
a partir da raiz. A aplicação destrutiva ocorre unicamente no cluster e
volume temporários criados pelo próprio ensaio. Não instala nem inicia
um daemon de agendamento real; a instalação e janela de produção
continuam dependendo de aprovação operacional.
