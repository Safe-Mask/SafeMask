# Indicadores e relatórios por equipe

O painel permite selecionar uma equipe do usuário ou todas as suas equipes e
um período inclusivo de datas UTC (até 24 meses de calendário). Aplicar as
duas datas habilita os downloads. CSV e PDF usam o mesmo recorte.

## API

- `GET /dashboard/overview`: indicadores, documentos recentes e prioritários
  (níveis 3 e 4) com estado real de processamento. Filtros opcionais `team_id`,
  `data_inicio`, `data_fim`.
- `GET /dashboard/conformidade`: totais de tarjas por tipo, por mês e por
  equipe, acessos negados somente nas equipes que o cargo permite auditar.
  Mesmos filtros. Sem datas, histórico por tipo, últimos N meses (6 por
  padrão) e 30 dias de negados.
- `GET /dashboard/relatorios/csv`: datas inicial e final obrigatórias,
  equipe opcional. Agregados equipe/mês, incluindo meses vazios. UTF-8
  com BOM, separador ponto e vírgula, nomes protegidos contra fórmulas.
- `GET /dashboard/relatorios/pdf`: resumo executivo dos mesmos agregados,
  consolidado e por equipe.

As consultas exigem login e vínculo à equipe da organização. Não distinguem
equipe inexistente de equipe sem permissão (403). Os indicadores de documentos
contam apenas documentos ativos, usando sua data de criação; os relatórios
não incluem títulos, conteúdo de PDFs ou achados individuais. O nível de
proteção definido no upload não é escore de risco; a taxa de censura indica
processamento concluído, não conformidade ou anonimização irrevogável.

## Validação local

A partir de `backend/`:

```sh
python -m pytest tests/test_relatorios_dashboard.py tests/test_painel_conformidade.py tests/test_frontend_relatorios_dashboard.py -q
```

Os testes exercitam isolamento, intervalo inclusivo, documento inativo,
fórmulas em CSV, extração de PDF, e scripts reais de interface em Node.js
com DOM e transporte simulados. A validação visual em navegador e o
PostgreSQL de homologação são complementares.

Issues: #113, #115, #116, #147, #148, #149, #150, #152, #97.
