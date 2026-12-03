# Integridade de documentos por SHA-256 (#280 / #90 / #81)

O SRS define RN-005, RNF-007 e a validação de download: conservar o hash
calculado na ingestão, conferir os bytes antes do acesso e recusar divergências.
O hash é um identificador de conteúdo, **não uma chave de criptografia, uma
assinatura digital nem prova de correção de tarjas**.

## Referências e entrega

- O original conserva `documentos.hash_documento`, SHA-256 do PDF recebido.
  Sua busca é pelo nome exato `<sha256>.pdf` (inclusive extensões legadas
  em maiúsculas); não por prefixo. O acesso e a geração parcial comparam
  a origem à referência já persistida.
- A migração **010_integridade_artefatos** acrescenta
  `documentos.hash_censurado VARCHAR(64) NULL`. Em novos uploads, lote ou
  reprocessamento bem-sucedido, o scanner recebe uma cópia privada dos
  bytes conferidos ou recém-validados; o hash dos bytes gerados e o nome da
  saída são persistidos na mesma transação. Cada documento e tentativa de
  scanner tem saída exclusiva, inclusive cópias multi-equipe. Revisões
  distintas do mesmo original não sobrescrevem versões anteriores.
  `/salvar-censurado` registra o hash dos bytes diretamente enviados,
  sem afirmar que suas tarjas estejam corretas; não existe original
  adicional criado por esse endpoint.
- Validação de ingestão: extensão, limite de tamanho (a leitura da aplicação
  é limitada a `MAX_UPLOAD_BYTES + 1`), assinatura e abertura do PDF, recusa de
  arquivos protegidos por senha. Em implantação, limitar também o corpo e
  concorrência no proxy/parser multipart; a leitura limitada não é proteção
  completa contra exaustão de recursos nem análise antimalware.
- A gravação endereçada por conteúdo não substitui arquivo preexistente:
  se não confere, recusa a ingestão. Se falhar a transação, remove somente
  saídas exclusivas novas que comprovadamente não têm referência no banco.
  Em resultado de commit ambíguo, preserva os bytes para revisão.
  Não remove automaticamente originais órfãos, pois podem ser compartilhados.
- Depois de autenticação, autorização, status e locks de armazenamento,
  uma cópia privada dos bytes é criada e conferida *antes* de registrar
  sucesso e iniciar a resposta. A mesma cópia é entregue com as proteções
  PDF existentes (tipo, CSP, nosniff e Range), sem reabrir o caminho original.
  A parcial é produzida a partir do snapshot do original; não reutiliza cache
  histórico e não persiste uma nova referência de conteúdo temporário.
  Respostas verificadas têm `X-SafeMask-Integridade: verificado`; falhas
  retornam 404 (ausente) ou 409 (integridade não confirmada) sem PDF,
  com `resultado=negado` e motivo `integridade_*` no evento de acesso.
  A API oculta nomes e caminhos físicos, hashes e conteúdo nos erros/logs.
- A restauração na lixeira de artefato novo também exige seu hash confiável;
  o fingerprint de continuidade do arquivamento não substitui a referência
  criada na ingestão/derivação.

A validação abrange alterações acidentais ou maliciosas do arquivo após
registro confiável, e evita a troca do arquivo entre verificação e entrega.
Um invasor que controle banco **e** storage, ou processo com acesso aos
snapshots privados, continua fora dessa garantia. Acesso de sistema às
pastas, conta da API, backups e banco deve ser restrito. A política não
implementa criptografia em repouso nem assinatura digital.

## Compatibilidade e ativação estrita

**Não há backfill automático.** Um PDF histórico censurado pode ter sido
alterado antes desta versão. Calcular o hash dele hoje e registrá-lo como
histórico confiável esconderia essa alteração. A migração não lê, modifica,
move nem apaga arquivos existentes e deixa `hash_censurado=NULL` no legado.

O endpoint histórico `/salvar-censurado` gravava exatamente os bytes enviados
sob o nome explícito `<hash_documento>.pdf`. Esses registros já têm referência
confiável e são verificados nos dois modos, sem preenchimento retrospectivo
da coluna nova. Isso não se aplica às versões históricas `*_tarjado.pdf`.

Por padrão, acesso **autorizado** à versão censurada legada bem localizada
sem referência confiável
permanece possível para evitar indisponibilidade em instalações existentes.
A resposta expõe `X-SafeMask-Integridade: legado-nao-verificado`, e o evento
de acesso registra `integridade_legado_nao_verificado`. Na parcial legada,
o original ainda precisa conferir com o hash já registrado; as coordenadas
históricas não são comprovadas por esse hash. O detalhe do documento expõe
`integridade_censurado: legado_nao_verificado` ou
`referencia_registrada` (não significa que os bytes atuais já conferiram),
sem expor hashes de armazenamento. Um valor de hash presente mas inválido
é erro, não legado compatível. Uma referência explícita que não existe
não procura outra revisão. Registros sem nome de arquivo explícito ou com
arquivo não localizado no volume configurado são recusados (404); caminhos
absolutos históricos, inclusive de Windows, são localizados exclusivamente
pelo nome explícito no volume. Revisar esses registros antes da atualização;
não usar uma busca por prefixo/hash ou abrir arquivos fora do volume.

Para recusar censurados e parciais legados sem referência confiável:

```bash
SAFEMASK_INTEGRIDADE_ESTRITA=true
```

Esta opção **não é ativada automaticamente**. Ausente ou `false` mantém
compatibilidade legada, mas qualquer outro valor explícito é conservador e
recusa os casos não verificados. O original sempre precisa de SHA-256
válido e correspondência dos bytes, independente do modo. Registros
antigos cujo hash original esteja malformado ou bytes tenham mudado exigem
investigação, não recebem dispensa de verificação. Se a política exigir
integridade de todas as entregas, o modo compatível não satisfaz a
aceitação completa de #280; não o confundir com garantia para o legado.

Antes de ativar estrito, inventariar em ambiente restrito os registros
concluídos que não têm referência de versão; revisar a disponibilidade,
a política de reprocessamento e a preservação das revisões históricas.
Reobter referências de fonte autenticada/confiável ou reprocessar **a partir
do original previamente verificado**, como nova versão autorizada e
auditada. O fluxo histórico pode conter revisões manuais impossíveis de
reproduzir automaticamente; não usar o arquivo atual como prova de sua
própria integridade, nem sobrescrever versões anteriores. Não há rotina
de migração de mídias reais nesta entrega.

## Implantação

- Fazer backup consistente de banco e volume, testar sua restauração.
- Atualizar todas as instâncias escritoras juntas; não misturar a rota de
  upload antiga que sobrescreve a saída legada e leitores novos. Executar
  boot/migração em ambiente isolado e conferir a versão 010.
- Garantir espaço para PDFs novos, inclusive cópias por equipe, e filesystem
  com suporte à criação de hard links atômicos no volume. Não há deduplicação
  de saídas específicas de documento; a retenção pode preservar artefatos
  até que a última referência ao original seja removida. As respostas criam
  snapshot privado temporário de tamanho igual ao PDF; dimensionar volume
  temporário e concorrência. Em interrupção abrupta do processo pode restar
  staging/snapshot privado; revisar sem remover arquivos referenciados.
- Testar acesso de cada cargo/organização, simular falta de arquivo e
  adulteração **somente em documentos sintéticos**, verificar auditoria.
  Monitorar recusa, espaço e falhas de armazenamento. Os eventos operacionais
  `integridade_ingestao`, `integridade_ingestao_lote` e
  `integridade_processamento_lote` sinalizam verificações negadas sem
  conteúdo ou caminhos de mídia.
- Rollback de código anterior requer plano compatível com o ledger de
  migrations (versão desconhecida impede boot antigo) e backup coordenado.
  Não apagar a coluna/versão 010 nem mídia histórica para forçar downgrade.

Testes: em `backend`, com ambiente de testes isolado, executar
`python -m pytest -q tests/test_integridade_documentos.py tests/test_migrations_versionadas.py`.
Eles verificam entrega válida, ausência, adulteração, separação de revisões
entre organizações, rollback, lixeira, parcial e troca após verificação.
Nenhum procedimento deste documento ativa política de produção.
