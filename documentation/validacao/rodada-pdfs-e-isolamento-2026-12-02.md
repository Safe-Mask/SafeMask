# Validação local — PDFs híbridos, Gemini experimental e escopo de equipes

**Data:** 02/12/2026 (Brasília). Base de comparação: main `b14fa70`.
Ambientes descartáveis, sem credenciais reais, sem alterar banco/servidor de
produção e sem enviar dados ao Gemini. Este relatório descreve a revisão
do código, não uma homologação empresarial.

## Resultado das suítes locais

- Backend: **974 aprovados, 4 pulados, 0 falhas** (105,95 s). Os quatro
  skips são telas sem avisos, não testes de OCR. Foram habilitados os
  ensaios PostgreSQL de backup, failover e expurgo e o OCR português real.
- Chromium: **12 aprovados, 0 falhas** (80,21 s).
- Scanner/OCR/Gemini: 57 testes focados aprovados (incluídos no total).
- Ruff, sintaxe JavaScript e `git diff --check`: sem erros.

## Evidências por frente

| Frente | Evidência | Resultado |
| --- | --- | --- |
| Detecção local (#88, #284) | PDF híbrido versionado com CRM textual e raster: análise, upload, original e parcial; OCR português real, inspeção de pixels e extração de texto | Cobertura das ocorrências ensaiadas e recusa de mapeamento inválido |
| Revisão de tarjas | IDs estáveis por conteúdo em PDFs híbridos, duplicatas, achados em ambas as fontes, desmarcação e acréscimo de trechos | Sem confusão de achado quando OCR retorna novos valores |
| NER local opcional | Modelo simulado com tipos divergentes para o mesmo valor; parcial de nível inferior | Preserva ambas as políticas; conserva a proteção mais restritiva |
| OCR | Ausência de Tesseract/idioma, caixa sem área, texto/coordenadas divergentes e prazo excedido | Recusa sem publicar PDF inseguro no cenário ensaiado |
| Gemini (#86, #284) | Fixtures fixas textual/digitalizada, HTTP simulado com schema, falhas, cota, resposta em blocos lenta e tentativa de ignorar achado obrigatório | Fechado por padrão; alvo obrigatório tarjado localmente; API real não exercitada |
| Gestão de equipes (#78, #187) | Vínculos cruzados legados, PATCH/DELETE, proteção do último líder, listagem, totais e cadeias de cargos | Referências externas excluídas das rotas ensaiadas |
| Auditoria/conformidade | JSON, CSV, indicadores e eventos sem referência | Isolamento em casos ensaiados, preservação de eventos históricos |
| Interface (#234) | Chromium: upload com 404 HTML, resposta de sucesso sem documento, grupos de cargo, achado obrigatório | Erro apresentado sem perder revisão, sem falso redirecionamento |

A revisão reproduziu cinco falhas de escopo antes da correção, além de
regressões de obrigatoriedade, prazo, classificação e categorias. A
verificação de escopo da auditoria foi também compilada para PostgreSQL;
ensaio SQLite com chaves estrangeiras ativas preservou eventos após
`SET NULL` sem os nomes das referências removidas.

## Reproduzir em laboratório

A partir de `backend/`, com dependências de desenvolvimento, Tesseract e
idioma `por` instalados, e um diretório temporário exclusivo para testes:

```bash
SAFEMASK_TESTE_OCR_REAL=1 python -m pytest -q tests/test_pdfs_hibridos.py tests/test_gemini_demo.py tests/test_ocr_indisponivel.py
python -m pytest -q tests/test_equipes_escopo_categorias.py tests/test_relatorios_escopo_legado.py
ruff check app scanner tests tests_interface
```

Para Chromium, seguir `tests_interface/conftest.py` e habilitar
`SAFEMASK_TESTE_INTERFACE=1`. Os PDFs em `scanner/fixtures/` foram
criados para regressão sintética; não substituir por cópias de clientes.
A suíte não necessita de credencial Gemini, e simula a fronteira HTTP.
A integração real tem autorização e passos separados em
[Como testar](../como-testar.md).

## Limitações e próximas decisões

- Páginas com imagens também requerem OCR (inclusive se houver texto
  pesquisável). OCR tem prazo por execução, não por documento. NER real
  opcional não foi homologado. A cobertura demonstrada não prova detecção
  de todos os dados em todos os formatos.
- Em páginas híbridas, máscaras fixas de CPF/e-mail não reproduzem
  caracteres reais; telefone recebe tarja opaca, por precaução quando
  fontes divergem. Rever aceite de RF-020 (#94).
- A chamada Gemini tem prazo total HTTP de 20 segundos, com uma consulta
  simultânea por processo. O scan continua síncrono em rotas de upload e
  análise; ensaiar disponibilidade/carga e mover o scan a execução
  aguardada fora do loop HTTP antes de uma implantação compartilhada.
- Não foi ativado Gemini nem enviada requisição ao provedor. #86, #284
  exigem homologação real com amostras fictícias; #278, #281 exigem aceite
  e reprodução pela equipe. #234 não prova estabilização do deploy real.
- Não há correção retroativa de artefatos antigos, criptografia em repouso
  nem certificação de conformidade. A integridade de legados sem hash
  confiável (#280) segue pendente.
- Eventos já sem FK não permitem reconstituir o escopo original do vínculo.
  CLI de expurgo ainda exige revisão de escopo para legados antes de
  execução real. A categorização não fecha todos os critérios #78/#187;
  não afirmar isolamento de todos os fluxos.
