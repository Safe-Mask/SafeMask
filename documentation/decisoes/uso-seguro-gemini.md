# Decisão proposta: uso seguro do Gemini no MVP (#278)

**Referência:** revisão de 02/12/2026, sobre main `b14fa70`.
**Status:** política conservadora e implementação experimental com validação local;
nenhuma chamada real ao provedor foi executada. Aceite da equipe pendente.
Issues relacionadas: #86, #281 e #284.

## Estado atual e finalidade

A detecção padrão ocorre no servidor: regex, validadores, OCR Tesseract e
NER local opcional. O Compose não instala NER. O código inclui um
adaptador experimental Gemini por API, desativado por padrão; somente a
reprodução exata dos dois PDFs versionados é elegível. A identidade do
arquivo inteiro é verificada por SHA-256; o conteúdo enviado é o da
amostra versionada, não o do upload arbitrário. O nome do arquivo ou uma
declaração de usuário não bastam. Arquivos não correspondentes seguem
somente o processamento local.

A API externa sugere achados; o SafeMask valida e mapeia as sugestões
às regiões do PDF localmente. O modelo não decide permissões e não
recebe credenciais de acesso ao banco, diretórios ou documentos reais.
Uma resposta inválida ou impossível de mapear impede a entrega
dependente dessa demonstração. Não configurar o adaptador em produção. A comunicação tem prazo total de 20 segundos, uma chamada simultânea por processo, sem redirecionamento, resposta de até 64 KiB. A revisão não permite desmarcar o achado obrigatório; o servidor também ignora tentativas de dispensá-lo.

## Política de demonstração

| Permitido | Proibido |
| --- | --- |
| Documento inteiramente criado para teste, com nomes e texto inventados e identificadores sintéticos | CPF, RG, e-mail, prontuário, contrato, extrato ou documento reais, mesmo de membros da equipe |
| Dados fictícios do seed e arquivos de teste do projeto, revisados antes de usar | Dados pessoais ou confidenciais, informações sensíveis de clientes, credenciais, tokens e chaves |
| Campos e fragmentos mínimos de conteúdo sintético necessários à validação | Envio do banco, log completo, diretório de uploads ou PDFs reais |

O roteiro [Como testar](../como-testar.md) deve usar a demo local hoje. Se o modo experimental
for habilitado, uma requisição envia conteúdo sintético ao provedor externo;
o processamento não será inteiramente on-premise. O responsável deve revisar o
payload e destino dos dados antes de liberar chamadas. Nunca usar modalidade
gratuita para documentos reais, mesmo que o operador pretenda censurá-los depois.

## Requisitos e critérios de homologação

1. Chave do serviço no servidor, em segredo de ambiente controlado; sem valor no
   Git, frontend, URL, prints, mensagens ou logs. Rotacionar se houver exposição.
2. Minimizar o payload; validar os campos de resposta, localização e categoria de
   cada achado, sem aceitar instruções que venham no texto do documento.
3. Limitar tamanho, timeout, concorrência e tentativas. Em indisponibilidade,
   limite de quota, resposta inválida ou ambiguidade de coordenadas, não afirmar
   que o documento está seguro; bloquear a entrega dependente ou exigir revisão.
4. Registrar somente operação, resultado, tempo, contagens e identificador
   interno necessário; não guardar conteúdo de prompt/resposta ou cabeçalhos.
5. Verificar que a tarja cobre a região correta e não deixa o conteúdo recuperável
   por texto, imagens ou camadas. Respeitar cargo e nível do documento.
6. Testar com simulador local e depois testar o provedor apenas com material
   sintético. Verificar indisponibilidade, timeout, quota, respostas malformadas
   e falso negativo. Não tratar resposta bem-sucedida como garantia de censura.

## Decisão para uso real

**Não autorizar uso com dados reais nesta etapa.** Antes de mudar esta decisão,
a equipe responsável deve validar modalidade contratual, termos vigentes,
retenção/uso de dados, localização e transferências, base legal, minimização,
segurança e responsabilidades, com apoio técnico e jurídico, registrando data,
versão/serviço, avaliação de riscos e aprovação. A configuração paga por si só
não prova adequação. A documentação oficial e os termos do provedor da API
devem ser revisados no momento da decisão, não inferidos de uma conta gratuita.

## Aceite a registrar (não realizado nesta revisão)

- [ ] Roteiro e amostras revisados pela equipe: 100% fictícios.
- [ ] Uso seguro, destino externo, modo experimental, ausência de homologação e limitações explicados
  ao professor e participantes.
- [ ] Logs e payloads de eventual integração inspecionados sem exposição de chaves.
- [ ] Decisão de proibição de dados reais aprovada e responsável identificado.
- [ ] Teste da API real e remoção das informações cobertas documentado (#284).
