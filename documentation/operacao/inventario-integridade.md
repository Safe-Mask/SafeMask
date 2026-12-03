# Inventário somente leitura antes da integridade estrita (#280)

A migração 010 acrescenta o SHA-256 da versão censurada recém-gerada ou
recebida, mas não calcula um hash retrospectivo para o legado. Antes de
considerar `SAFEMASK_INTEGRIDADE_ESTRITA=true`, é necessário saber quantos
registros têm referência confiável e quais exigem revisão, inclusive na
lixeira. Este inventário **não corrige, não reprocessa nem promove arquivos
legados**; produz somente contagens agregadas no escopo autorizado.

## Preparação

1. Fazer backup consistente do banco e volume na mesma janela, com acesso
   restrito. Restaurar e confirmar em ambiente isolado, preferencialmente
   montado somente leitura. Nunca usar documentos reais para testes de
   arquivo corrompido, ausente ou trocado.
2. No laboratório/restauração aprovada, confirmar a parada de todos os
   escritores (API, workers, expurgo, cópias/migrações e processos externos).
   Não executar sobre uma instalação ativa sem revisar a janela e obter
   autorização operacional. A verificação pode demorar proporcionalmente
   aos bytes armazenados e à quantidade de documentos.
3. Fornecer ao processo `DATABASE_URL` explicitamente, apontando para o
   banco aprovado, com conta de banco de leitura restrita. Fornecer
   `SAFEMASK_PASTA_UPLOADS` como caminho absoluto do volume correspondente,
   já existente, contendo `originais` e `censurados`. O comando não cria
   pastas, tabelas nem migrations e não importa/inicia a API.
4. Selecionar o ID de um líder autorizado da organização a revisar. O
   relatório inclui apenas equipes que esse usuário atualmente lidera
   na própria organização; inativos e pendentes também entram no escopo.
   Vínculos inconsistentes cujo autor pertence a outro tenant são
   excluídos sem leitura dos arquivos nem contagem. Um líder de outra equipe/organização precisa de inventário próprio.
   O ID não substitui autenticação operacional: restringir acesso à conta
   de sistema e à credencial do banco. Não compartilhar esses agregados
   com destinatários não autorizados.
5. Linux com descritores de diretório, `O_NOFOLLOW` e `O_NOATIME` é exigido.
   Os diretórios/arquivos de mídia devem pertencer à conta de leitura, ou
   estar montados somente leitura quando a abertura sem atime não for
   permitida. Não ampliar privilégios do inventário para contornar erros.
   Não seguir links simbólicos, inclusive nos componentes do volume.
   Para SQLite, usar **cópia offline consistente** de arquivo absoluto
   existente, sem WAL/SHM/journal e sem links. A conexão SQLite é imutável
   e somente leitura; uma montagem somente leitura também evita atualização
   de atime pelo sistema no arquivo do banco.

## Executar somente inventário

Após confirmar a preparação, dentro de `backend` com as dependências
instaladas:

```bash
python -m app.tarefas.inventariar_integridade --operador-id ID_LIDER --confirmar-pausa-escritas
```

Não há opção de aplicar ou alterar dados. A confirmação representa a
pausa efetiva dos escritores, não inicia/para a aplicação automaticamente.
A operação usa transação de leitura (PostgreSQL: repeatable read, read
only; SQLite: query-only e snapshot offline) e tenta obter a trava de
armazenamento exclusiva já usada por uploads/retenção. Se ocupada, encerra
sem ler PDFs, sem esperar indefinidamente. A trava SQLite em memória não
coordena processos distintos; por isso a cópia offline é obrigatória.
A leitura de mídias é feita em blocos, diretamente de descritores de
arquivos regulares, com identidade, tamanho, mtime e ctime comparados
antes e depois. Não gera cópias temporárias de PDFs. Se detectada alteração
do volume durante a inspeção, recusa o relatório como incompleto.

O resultado é um único JSON com contagens, sem IDs de documentos, nomes,
caminhos, hashes, conteúdo, chaves, e-mails ou credenciais. Nenhuma linha de
auditoria é gravada no banco. Não enviar a configuração privada junto com o
resultado. Mesmo as contagens podem revelar tamanho do acervo; restringir
o acesso conforme a autorização.

### Ler o resultado

- `documentos`: totais ativos/inativos/concluídos e metadados de referência
  na coluna `hash_censurado`: ausente, registrada (formato SHA-256 válido)
  ou inválida. `legados_concluidos` conta os concluídos cuja coluna está
  ausente; isso inclui versões históricas de `salvar-censurado` com nome
  explícito `<hash_documento>.pdf`, verificadas pelo SHA-256 de ingestão já
  existente. Para identificar os efetivamente não verificáveis, consultar
  também a classificação dos artefatos; fila/erro podem não ter versão pronta.
- `originais` e `censurados`: contagens independentes, cada uma soma
  exatamente o total de documentos no escopo, **não** número de arquivos
  físicos. Uma mídia compartilhada pode ser contada mais de uma vez.
- `verificado`: bytes correspondem à referência existente. Não comprova
  procedência do legado, qualidade das tarjas ou cifragem.
- `legado_sem_referencia`: arquivo censurado regular localizado, sem SHA
  de versão confiável. O comando nem abre os seus bytes para calcular um
  hash retrospectivo.
- `referencia_invalida`: SHA original/censurado inválido, nome de versão
  incompatível com o registro, ou referência incompatível com o estado.
  Uma referência inválida é classificada antes de ler a mídia.
- `ausente`: nome esperado não localizado no volume; `divergente`: bytes
  não conferem; `irregular`: link, diretório ou outro arquivo não regular;
  `instavel`: mudança observada durante leitura; `ambiguo`: mais de um
  candidato exato de original (variante de caixa); `indisponivel`: outra
  falha de leitura, incluindo falta de permissão de abrir sem atime.
- `nao_previsto`: versão censurada ainda inexistente em fila/erro sem
  referência de saída; ou original não criado por `salvar-censurado`
  (nome dedicado com hash correspondente, ou evento histórico de upload
  censurado disponível). Se evento histórico já tiver saído da auditoria
  e o registro não tiver referência nova, a ausência do original deve
  ser revisada, não assumida legítima.
- `ativos_concluidos_pendentes`: quantos documentos ativos entregáveis têm
  ao menos uma pendência nos artefatos; cada documento conta uma vez.
  `documentos_com_pendencia` inclui os inativos, estados inválidos,
  documentos com erro e os ainda em processamento. Os três contadores
  específicos explicitam os últimos estados.

O inventário não segue o antigo caminho absoluto do banco nem procura
outra revisão/cache se a referência não localizar o PDF autorizado dentro
do volume. Essa política é deliberadamente mais conservadora que algumas
compatibilidades antigas de entrega. Revisar divergências manualmente;
uma referência de nome não reconhecido não autoriza leitura de qualquer
arquivo. Não existem detalhes por documento no JSON; qualquer investigação
individual exige acesso próprio, restrito, autorizado e fora do comando.

Códigos de saída:

- **0:** inventário concluído sem pendência detectada no escopo.
- **1:** inventário concluído com pendências (inclusive legado não verificado
  e processamento não concluído).
- **2:** argumentos/configuração/operador inválidos, trava ocupada,
  volume/banco indisponível ou inventário incompleto. Não produz relatório
  de sucesso parcial, nem mensagens técnicas de credenciais ou caminhos.

## Remediação e decisão de ativação (fora do inventário)

- Separar ausências, divergências, ambiguidade e problemas de referência
  de documentos legados sem SHA confiável. Preservar os originais,
  artefatos, auditoria e backups enquanto se investiga.
- Para o legado sem SHA da versão, somente uma **referência independente,
  autenticada e confiável existente antes da dúvida** (por exemplo,
  manifesto assinado mantido separadamente) pode estabelecer integridade
  histórica. Nunca calcular o SHA atual e gravá-lo como prova retroativa.
- Quando autorizados a reprocessar, usar original anteriormente verificado,
  considerar regras e revisões históricas, gerar **novo registro/versão**
  por fluxo aprovado e auditado, sem sobrescrever o legado. Reprocessamento
  pode mudar as tarjas e precisa validar a proteção esperada. Não há
  reprocessamento em massa nem atualização de SHA neste comando.
- Repetir o inventário sobre cópia consistente após as ações autorizadas.
  Só recomendar modo estrito quando escopo completo estiver revisado,
  ativos sem pendência, fila/erros tratados e restauração de inativos
  considerada, com backup e plano de contingência. Um código 0 isolado
  não comprova o acervo todo, nem futuras operações, nem garante
  disponibilidade em produção. Habilitar o modo estrito é decisão
  operacional separada; não acontece via inventário.

## Validação local

A partir de `backend`, em ambiente de teste isolado:

```bash
python -m pytest -q tests/test_inventario_integridade.py
```

A fixture usa banco SQLite descartável e mídias fictícias: verifica
agregação por líder/organização, ausência, alteração, legado, caminhos
inválidos, links, mudança concorrente, trava ocupada, transação de leitura,
guardas de configuração, códigos de saída e conteúdo/mtime de arquivos
inalterados. Nenhum teste aponta para bancos ou mídias de produção.
