# Lixeira opcional de documentos (#144)

## Escopo

Exclusão lógica e restauração autorizada, sem mudança da política de
entrega de arquivos ativos. O expurgo tem fluxo operacional separado
e permanece desabilitado até autorização explícita. A ausência da variável
`SAFEMASK_RETENCAO_DOCUMENTOS_DIAS` mantém a exclusão definitiva anterior.
Um valor explicitamente vazio, zero, negativo ou inválido recusa a exclusão
(503) em vez de apagar definitivamente. Para habilitar, o responsável define
um número inteiro positivo de dias de recuperação após revisar a política
de dados e a cópia de segurança. Não há prazo padrão. O Compose repassa a variável do ambiente do operador
somente quando definida.
Não alteramos nem configuramos ambientes existentes.

Preparar backup consistente de banco e PDFs antes de atualizar e verificar
a migração 008 em ambiente isolado. Registros inativos antigos continuam sem
prazo/fingerprint, e não são reativados automaticamente. O UTC de
arquivamento e o limite de restauração fixam-se no momento da exclusão; mudar
a variável depois não modifica prazos existentes. Desabilitar a configuração
não elimina os itens arquivados.

## Uso e autorização

Ao excluir um documento com lixeira habilitada, um líder de sua equipe
confirma a operação. Arquivos e achados persistem; o registro fica inativo,
não aparece em listagens, contagens, indicadores, fila ou downloads de
rotina. A API devolve `modo` e `expurgo_em` (limite de restauração); a tela
confirma o modo esperado e recusa mudança de política entre visualizar e
excluir. A exclusão legada continua preservando todas as referências
compartilhadas, inclusive arquivadas.

- `GET /documentos/lixeira`: metadados mínimos das equipes lideradas,
  sem hash, caminho de armazenamento ou PDF.
- `POST /documentos/{doc_id}/restaurar`: somente líder atual da equipe,
  antes do limite, com arquivos ainda existentes. A restauração preserva
  o mesmo registro, achados e política de acesso; não cria PDF novo.
- Arquivos pendentes/processando não são excluíveis. Operações disputadas
  pela fila ou gravações podem retornar 409; aguarde e tente novamente.
  PostgreSQL usa advisory lock entre processos; SQLite exige processo único.
  Usar apenas instâncias da versão atual sobre o mesmo banco/volume.

A auditoria registra exclusão lógica e restauração na mesma transação
da transição. Se não puder registrar, a transição não é confirmada.
Downloads iniciados antes de arquivar podem completar sua entrega;
a lixeira impede novos acessos, não revoga bytes já baixados.

## Verificação e limites

A restauração de versões concluídas compara o fingerprint SHA-256 dos
bytes da tarja arquivada com os bytes existentes no caminho exato
esperado, dentro de `censurados`; não confia em fallback por prefixo,
caminho externo ou link simbólico. O original deve coincidir com o
SHA-256 de ingestão e não pode haver nomes originais ambíguos.
Para históricos da rota salvar-censurado, a versão `<hash>.pdf` é
verificada com o próprio SHA-256 de ingestão.

O fingerprint da lixeira existe somente para provar **continuidade**
durante o período inativo: não prova que uma tarja antiga já era autêntica
no momento do arquivamento, não carimba versões legadas e não altera
entrega de documentos ativos. A verificação global de integridade e a
separação física de diferentes revisões continuam no escopo de #280.
Arquivo ausente/alterado pode ser ocultado na lixeira, mas não restaurado
por este fluxo. Se exigir recuperação, usar backup confiável, revisar
permissões e encaminhar para procedimento aprovado.

**Depois do prazo o registro continua na lixeira, sem restauração pela
interface, até um expurgo expressamente autorizado.** O procedimento
[de expurgo (#145)](../operacao/expurgo-documentos.md) é somente simulação
por padrão, com exemplo de agendamento inativo. Retenção de backups,
suspensão de descarte e arquivos inconsistentes exigem revisão separada.
Não ativar política sem aprovar procedimento e capacidade de armazenamento;
não prometer eliminação total de dados.

Testes feitos exclusivamente com PDFs e banco fictícios. Nenhum arquivo
real foi removido, nenhuma política foi ativada.
