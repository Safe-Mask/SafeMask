# Validação local da máscara de e-mail (RF-019, #128) e cobertura de tarjas (#284)

Base de implementação: `ff83ca1` (02/12/2026). Somente amostras sintéticas
e banco/pastas temporários foram utilizados. Não houve integração ou consulta
à API Gemini, acesso ao serviço publicado nem processamento de arquivos reais.

## Máscara de e-mail

O requisito RF-019 da [Especificação de Requisitos de Software (p. 17)](../Especificação%20de%20Requisitos%20de%20Software%20-%20SafeMask.pdf)
determina substituição por `**@**`. A máscara constante não revela nenhuma
letra, dígito, extensão, subdomínio ou comprimento do endereço original.
Na revisão de tarjas (API `POST /documentos/analisar`) o valor mascarado é
exatamente `**@**`. A versão censurada e as regiões protegidas na versão
parcial são rasterizadas e recebem o marcador sobre fundo preto; se a caixa
for pequena demais para o marcador legível, mantém-se a cobertura preta
integral, com prioridade para a proteção. CPF e telefone conservam as
máscaras anteriores; a política de autorização não foi alterada.

Quando achados compartilham a mesma região protegida, nenhuma máscara
que reutilize caracteres reais pode reapresentá-los: nesse conflito, aplica-se
tarja opaca, mantendo os itens e seus níveis. O marcador de e-mail é desenhado
por último na região protegida. Na revisão, achados sobrepostos usam marcador
genérico sem fragmentos do valor; e-mails conservam `**@**` e telefones isolados
conservam as máscaras anteriores. O caso é validado com PDF textual e PDF
digitalizado fictício (posições OCR simuladas), comparação dos pixels da
região protegida e teste da revisão, sem serviços externos.

## Cobertura e derivação parcial

- Todas as ocorrências detectadas precisam ter coordenadas válidas e mapeáveis;
  uma ocorrência não mapeada ou uma caixa inválida impede a geração do PDF.
- O OCR utiliza as expressões completas, inclusive tokens curtos, e os pixels
  do raster. Divergências entre texto OCR e posições ocasionam recusa.
- A versão parcial só é produzida quando todas as caixas solicitadas têm
  cobertura e pertencem às páginas existentes. Uma caixa inválida não pode
  ser descartada silenciosamente.
- A rota parcial não reutiliza arquivos de cache cuja cobertura não foi
  comprovada. Deriva novamente em diretório temporário exclusivo, removido
  ao final da resposta normal. Arquivos antigos permanecem intactos.
  Falha de mapeamento retorna HTTP 409 com evento de acesso negado, sem
  servir automaticamente outro PDF. A versão integralmente censurada legada
  continua disponível pela rota própria, sem exigir hash novo.
- O custo de renderização por pedido é maior; cache persistente só deve voltar
  após mecanismo confiável de versionamento, validação e integridade (#280).

## Evidência automatizada

`test_cobertura_tarjas.py` reproduz regressões de caixas válidas misturadas
a inválidas, páginas ausentes, valores não finitos, repetição de achados,
mapeamento incompleto, OCR e deslocamento do raster, e caixa invertida.
`test_mascara_email.py` verifica a máscara fixa, PDF textual e digitalizado
com OCR simulado, recusa de desenho ilegível fora da caixa e a versão parcial.
`test_entrega_niveis.py`, `test_matriz_acesso.py` e
`test_validacao_backlog.py` verificam a derivação por cargo, recusa no lugar
de cache legado, preservação dos arquivos antigos e a ausência de camada de
texto. `test_revisao_tarjas.py` valida que a revisão não expõe o e-mail.
Primeiras regressões falharam na base (24; mais 3 casos em rodada adicional).
Depois das correções, 168 testes focados passaram. Ruff sem erros nos
módulos/testes alterados. A suíte isolada resultou em 768 aprovados e 4
ignorados previstos. Ensaio complementar com Tesseract real em inglês
identificou CPF e e-mail sintéticos e confirmou ausência dos valores no PDF
protegido por extração de texto e novo OCR; o pacote de idioma português
não estava disponível neste laboratório.

Reprodução a partir de `backend/`, usando o ambiente virtual de testes:

```bash
lab="$(mktemp -d)"
TMPDIR="$lab" SAFEMASK_PASTA_UPLOADS="$lab/uploads" ENVIRONMENT=test \
python -m pytest -q tests/test_cobertura_tarjas.py tests/test_mascara_email.py \
  tests/test_coordenadas_e_ner.py tests/test_entrega_niveis.py \
  tests/test_matriz_acesso.py tests/test_revisao_tarjas.py \
  tests/test_validacao_backlog.py tests/test_scan_salva_tarjas.py \
  tests/test_descensura_parcial_espaco.py
```

## Limitações e critérios que permanecem abertos

A ausência de camada textual ou o sucesso da renderização não prova cobertura
de dados não encontrados. Os testes de mapeamento não validam metadados
historicamente incompletos: uma tarja antiga que nunca foi registrada não
pode ser inferida das caixas existentes. PDFs híbridos, páginas com texto
visível e imagens, orientações, conteúdo complexo e OCR real em português
devem ser avaliados adicionalmente. A verificação da API Gemini com dados
fictícios está pendente. Ainda não há comprovação de integridade/isolamento
global dos artefatos legados ou de todos os novos uploads individuais;
essa frente deve ser tratada de forma coordenada com #280. A mudança não
reprocessa, expurga ou modifica documentos previamente armazenados.

**#284 permanece aberta:** não declarar que todos os dados sensíveis de PDFs
arbitrários são irrecuperáveis. #128 passou nos testes locais da máscara
prescrita pelo RF-019; ainda cabe homologação da equipe no ambiente de uso.
