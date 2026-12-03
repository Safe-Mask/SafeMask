# Solicitação e aprovação adicional de desmascaramento (#133, #136, #108)

Este fluxo **não altera cargos nem concede exceções à matriz RBAC**. Um pedido
só pode ser feito por membro da equipe dona de documento ativo e concluído,
para a versão que seu cargo e nível de segurança já permitiriam. O aprovador
é outro líder atual dessa mesma equipe e organização. Não há autoaprovação.

## API autenticada

Todas as rotas usam o token de acesso habitual. Fora da equipe/organização,
inclusive durante o processamento de outro documento, retornam 404.

- `POST /documentos/{doc_id}/solicitacoes-desmascaramento`, JSON:
  `{"versao":"original","motivo":"verificacao"}` (201).
  Versão: `original` ou `parcial`; motivo controlado: `verificacao`,
  `auditoria`, `atividade_autorizada`. Não enviar texto livre, nome,
  dado pessoal ou informações do PDF. O motivo é apenas um metadado
  contextual do pedido, não uma autorização nem validação de sua necessidade.
- `GET /documentos/{doc_id}/solicitacoes-desmascaramento`: o solicitante
  lê seus pedidos; líderes da equipe leem os pedidos daquele documento.
  Retorna IDs, versão, motivo, estado e prazos; nunca hashes ou caminhos.
  Também informa `aprovacao_exigida`, `versao_permitida` (ou null),
  `pode_solicitar`, `pode_baixar` e, por pedido, `proprio` e
  `acoes_permitidas`. Estado `invalidada` indica perda de vigência mesmo
  antes de uma nova decisão persistida. A resposta não deve ser armazenada
  em cache. Os indicadores representam o instante da consulta; cada
  solicitação, decisão e acesso é revalidado no servidor.
- `POST /documentos/{doc_id}/solicitacoes-desmascaramento/{solicitacao_id}/decisao`,
  JSON `{"acao":"aprovar"}`. Ações: `aprovar`, `recusar`, `revogar`.
  Outro líder decide pedido pendente; o solicitante pode revogar seu
  próprio pedido e o líder da equipe pode revogar pedidos vigentes.

O prazo inicial proposto é 24 horas para decidir e 60 minutos a partir da
aprovação. Pedido pendente/aprovado vigente não é duplicado (409).
Após expiração, recusa, revogação ou invalidação pode ser criado novo pedido;
a decisão anterior não é transferida. Mudança de cargo, remoção de vínculo
ou arquivamento na lixeira invalidam solicitações vigentes. No acesso são
revalidados vínculos atuais do solicitante/aprovador, organização, equipe,
documento, nível de acesso, versão e expiração, incluindo mudanças dos
itens/tarjas que determinam a versão parcial. Aprovação e trilha de auditoria
são gravadas na mesma transação; uma falha de auditoria impede a confirmação.
A trilha registra ação, documento/equipe e ID/versão do pedido; o motivo
não vai à trilha nem ao log operacional. O bloqueio por documento coordena
transições concorrentes e fica ativo durante a construção da resposta;
um cargo divergente da leitura inicial recusa a entrega (409). A
autorização é avaliada em cada nova requisição, não revoga bytes já
entregues ou em trânsito.

## Ativação opcional da condição adicional

`SAFEMASK_EXIGIR_APROVACAO_DESMASCARAMENTO` aceita `true` / `1` para
exigir aprovação adicional; ausente ou `false` / `0` conserva o comportamento
RBAC original. Valor inválido impede a entrega das versões sensíveis (503),
não desativa a proteção silenciosamente. Os endpoints de pedido e decisão
podem ser usados sem ativar a exigência (por exemplo, para homologação).
Após ativação, acesso via `GET /documentos/{doc_id}/original` ou
`GET /documentos/{doc_id}/parcial` exige aprovação vigente para a versão
**efetivamente entregue**, além da matriz RBAC. O acesso tarjado não muda.

A rota histórica `/parcial` entrega o original a quem já atinge o nível
mínimo de acesso integral; nesse caso, solicite aprovação `original`. Um
pedido `parcial` não autoriza a versão integral nem se transforma em
aprovação integral se a política for alterada. Um usuário cujo cargo não
permita o original não consegue sequer solicitar esse acesso.

Antes de ativar, homologue a API e os prazos com a equipe: documentos de
equipe com um único líder podem exigir a promoção autorizada de outro
líder para que decisões sobre pedidos do primeiro sejam possíveis.
A ativação em produção depende de treinamento e configuração explícita.

## Tela de descensura

Com a condição adicional ativada, abra o detalhe do documento em
**Descensura**. A tela consulta as permissões atuais da API e mostra somente
a versão permitida pela matriz. Selecione um motivo da lista e solicite a
aprovação. Outro líder da equipe, acessando o mesmo detalhe, pode aprovar
ou recusar o pedido; o solicitante não pode aprovar o próprio pedido.
É possível revogar pedidos vigentes conforme as ações autorizadas pela API.
O botão de download permanece bloqueado até a aprovação daquela versão,
e a entrega é revalidada a cada requisição. Atualize as solicitações para
ver o estado mais recente (inclusive expiração e invalidação); uma decisão
concorrente ou erro não é exibido como aprovação. Não são exibidos dados
livres do documento na lista de pedidos.

Com a condição desativada, ou com um backend antigo sem a rota de
aprovações (404 inicial), o painel fica oculto e a matriz RBAC mantém
o comportamento anterior. Uma falha de consulta (p.ex. 403/503) bloqueia
a descensura até a consulta ser confirmada. Uma negativa no download não
libera o acesso; a tela consulta novamente o servidor. A prévia censurada
continua independente do fluxo adicional.

Com a funcionalidade de integridade, o detalhe diferencia referência
registrada, legado sem verificação e referência inválida. O texto "Verificado
nesta entrega" só aparece após a resposta da prévia com o cabeçalho de
integridade `verificado`; não é garantia de uma futura entrega. A aprovação
não dispensa a verificação dos bytes nem a homologação da censura.

Teste local opcional (Chromium Playwright, API e usuários fictícios):
```sh
cd backend
SAFEMASK_TESTE_INTERFACE=1 python -m pytest tests_interface/test_aprovacao.py -v
```
Nenhum ambiente ou usuário real é necessário.

O schema aditivo `009_aprovacoes_desmascaramento` cria a tabela de pedidos;
não concede aprovações a documentos existentes. A migration de integridade 010 foi acrescentada depois da 009,
pois o histórico aplicado é um prefixo ordenado.
Faça backup de banco e mídia antes da implantação; rollback para versão
com schema anterior exige uma estratégia de recuperação validada. O histórico de pedidos
é apagado quando o documento é eliminado fisicamente; a trilha de auditoria
segue a política da instalação. Retenção própria de pedidos, aprovação
excepcional acima da matriz (#95/#80), prazo final e política de produção
continuam decisões da equipe. Nenhuma exceção foi implementada.
