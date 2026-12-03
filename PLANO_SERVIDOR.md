# PLANO SERVIDOR — SafeMask como serviço documental da empresa

> **Supersedes `PLANO_AVANCADO.md`** (multi-tenant SaaS). Nova direção acordada com o professor.
> Revisão documental: 01/12/2026 · referência `main @ 4f50bd1`. Os estados abaixo foram conferidos no código; a revisão documental inicial não executou a suíte. A [validação local posterior](documentation/validacao/issues-validacao-dezembro.md) registra testes e pendências; não comprova prontidão para produção.

---

## 1. A virada (o que é o produto agora)

Antes: app web onde pessoas sobem PDFs, IA tarja tudo igual pra todo mundo, download por necessidade.

Agora: **SafeMask é o intermediário dos documentos da empresa**.

- A empresa instala o serviço no próprio servidor (1 instalação = 1 empresa)
- Os documentos ficam **centralizados e sob o controle do sistema** (originais nunca expostos direto)
- Quando alguém **pede** um documento, o sistema identifica o **nível/cargo** da pessoa
  (login próprio mantido) e entrega a **versão censurada adequada** para ela
- Auditoria de "quem pediu o quê e que versão recebeu" é requisito de venda
- Frontend existe, mas é **painel administrativo simples, por empresa** — não é o produto
- Direção de deploy: servidor próprio (on-premise). O fluxo legado Render/Vercel ainda existe no código e não foi removido nesta revisão.

### Fundação que já existe e sustenta o modelo

| Peça | Onde | Por que importa |
|---|---|---|
| Mapa estruturado dos dados sensíveis | `DadoSensivel` (`coordenadas`, `espaco_coordenadas`, `nivel_requerido`) | Permite reconstruir o doc conforme o nível de quem pede |
| Reconstrução por persona | `DocumentScanner.gerar_pdf_parcial()` + `GET /documentos/{id}/parcial` | **Já é o fluxo pedido pelo professor** — só falta virar o fluxo padrão |
| Política de visibilidade | `PoliticaNivel` (tipo_entidade → nivel_requerido, por equipe) | Ajuste fino sem código |
| RBAC/níveis | `Cargo` (membro=1, supervisor=2, líder=3), `UsuarioEquipe`, `autorizacao.py` | "Quem pede" já tem identificação segura |
| Auditoria | `log_auditoria` (+ rotas consulta/CSV) | Registra ações e versões; retenção e recuperação ainda precisam de validação |
| Detecção existente | regex + validadores, OCR Tesseract e NER local opcional (`backend/scanner/scanner.py`) | O Compose padrão não inclui NER; adaptador Gemini experimental desligado por padrão, sem homologação do provedor |
| Migrações no boot | `app/main.py` + `database.py` (`create_all` + `garantir_schema_*`) | Migrações incrementais no boot; restore e compatibilidade precisam de teste |

---

## FASE 1 — Fluxo de documentos no centro  ← EM ANDAMENTO (prioridade)

> Objetivo: bulk upload + fila + download dinâmico como a entrega padrão.

- [x] **1.1 Bulk upload**
  - `POST /documentos/upload/lote` — multipart com vários PDFs numa requisição
  - Validação (magic bytes `%PDF-`, 20 MB) reaproveitada de `core/uploads.py`
  - Retorna `doc_id` + status inicial para cada arquivo
- [x] **1.2 Fila em memória com recuperação persistida (#282)**
  - ThreadPoolExecutor (1–2 workers — scan/OCR são pesados) em `core/fila.py` (novo)
  - `status_processamento`: `AGUARDANDO → PROCESSANDO → CONCLUIDO | ERRO`, status persistido por doc; a tarefa em execução fica na memória
  - Expor status e recuperação/retry à UI; atualmente a listagem apresenta status, detalhes do documento pela rota `GET /documentos/censurados/{id}`
  - Falha isolada por arquivo: um PDF quebrado não trava o lote
- [x] **1.3 Download dinâmico como padrão**
  - `GET /parcial` promove a entrega principal (original só nível ≥ 3, tarjado fixo quando não há itens a cobrir; derivação inválida responde 409)
  - **Derivação validada por pedido:** não reutiliza versões parciais antigas; qualquer caixa inválida impede a entrega. A restauração de cache verificável depende de integridade e isolamento dos artefatos (#280).
- [x] **1.4 Auditoria formalizada**
  - Todo download registra: `doc_id, nivel_cargo_requisitante, versao_entregue (n/n), motivo`
  - Acesso negado também (já há `registrar_acesso_negado` — padronizar mensagens)
- [x] **1.5 Testes do fluxo**
  - `test_upload_lote.py`: lote com 3 PDFs (1 quebrado de propósito), fila processa, status correto
  - `test_entrega_niveis.py`: mesmo doc pedido por 3 cargos → 3 versões certas e nova validação a cada pedido
  - e2e (`scripts/e2e.py`) atualizado com o fluxo lote→scan→pedidos por nível
- [x] **1.6 Painel de lote (#283)**
  - Wizard de upload aceita múltiplos arquivos + fila visível (status em tempo real, polling)
  - Lista de documentos passa a priorizar "abrir versão conforme meu nível" (comportamento atual já ok — revisar textos pra cara de painel admin, não app de usuário)

## FASE 2 — On-premise de verdade (dep. Fase 1)

- [x] **2.1 Docker Compose**: serviços `db`, `api` e `web`, volumes persistentes e Tesseract `por` no build. NER não embutido; Gemini segue desligado na demo padrão.
- [x] **2.2 Telas locais**: nginx serve a raiz e o frontend; `config.js` usa a API local. Não é necessário servir os estáticos pelo FastAPI para a demo.
- [x] **2.3 Seed de instalação (#285)**: seed fictício e modo empresarial opcional para banco vazio, com administrador inicial e cadastro por convite na mesma empresa. Ver [instalação empresarial](documentation/operacao/instalacao-empresa.md). No modo padrão, cada cadastro público continua criando uma organização.
- [x] **2.4 Suporte a `DATABASE_URL` local**: PostgreSQL no Compose; SQLite é usado em testes.
- [ ] **2.5 Limpeza cloud**: remover `render.yaml`, `vercel.json`, `scripts/warmup.sh`, referências Neon/Render de `docs/` e README
- [ ] **2.6 E-mail opcional**: Brevo só com env ativa; recuperação de senha por admin do painel (ou desativada)
- [x] **2.7 Guia de demonstração**: [documentation/como-testar.md](documentation/como-testar.md) — requisitos, Compose, seed fictício, Tesseract e primeiro acesso; teste pela equipe ainda necessário.

## FASE 3 — Watch de pasta (dep. Fase 2)

- [ ] **3.1** Worker com `watchdog` (ou cron/polling) monitorando pasta configurável
- [ ] **3.2** Ingestão automática → mesma fila/dedupe por hash → mesma auditoria
- [ ] **3.3** Config no `.env` (`WATCH_DIR`, organização/padrão de equipe, política padrão) — off por default

## FASE 4 — Simplificação e polimento (dívida do modelo antigo)

- [ ] **4.1** Cortar multi-org (`tenancy.py`, `garantir_schema_organizacoes`, backfill) — 1 org fixa
- [ ] **4.2** Cortar upload multi-equipes + `duplicar_itens_sensiveis` (item tem 1 dono)
- [ ] **4.3** Cortar `POST /documentos/salvar-censurado` (upload de PDF já tarjado fora; inconsistente com "original sob controle")
- [ ] **4.4** Tarja em camada de texto (pypdf/reportlab) como opção — não rasterizar sempre; PDF menor e pesquisável
- [ ] **4.5** Métricas de uso no painel (docs por nível, acessos negados, top tipos censurados) — alimento pro professor/apresentação
- [ ] **4.6** Limpar legados: `chave_criptografica` sem uso, raster 150 dpi default enquanto 4.4 não existe

## Descartados deliberadamente (não fazer)

- Multi-tenant SaaS / isolamento por organização nas rotas (aqui 1 instalação = 1 empresa) — ver plano antigo em `PLANO_AVANCADO.md`
- Firewalls de rede, DLP de sistema de arquivos, monitorar máquina usada — fora de escopo
- Frontend mobile/desktop — painel web simples basta
- CI/CD Render e free-tier warmup como alvo de implantação. Os arquivos legados ainda permanecem.

## Riscos / decisões abertas

- [x] Identidade = login próprio (decidido com usuário) → auth atual fica
- [x] Ingestão = bulk agora, watch depois (decidido)
- [x] Deploy = alvo on-premise (decidido; configurações cloud legadas ainda presentes)
- [ ] Demo pro professor: rodar em servidor local/VM com Compose (3 serviços + OCR) — definir host antes da apresentação
- [ ] "Nunca guardar original legível no disco": hoje o original fica em `uploads/originais/` (pasta configurável); cifragem em repouso é pendente (#132), e o campo de chave/hash não prova criptografia.
- [ ] Grande volume (milhares de PDFs): OCR sequencial pode demorar dias — avaliar workers paralelos por página na Fase 1.2 se caso real pedir

## Entrega com Gemini e critérios de segurança (#281, #278)

A integração por API é o objetivo atualizado do MVP. O código contém um
adaptador experimental desligado por padrão e limitado às amostras fictícias
fixas. A homologação real exige credencial autorizada, modelo disponível na
conta, teste do provedor e verificação das tarjas finais. O NER local
continua opcional; a demo padrão em Docker usa regex, validadores e OCR.

| Issue | Estado verificável / critério restante |
| --- | --- |
| #86 | Adaptador experimental; verificar chamada real, quota, falhas e tarjas em PDF fictício. |
| #278 | Política de dados fictícios e aprovação para uso real: [decisão](documentation/decisoes/uso-seguro-gemini.md). |
| #280 | Integridade de novos artefatos e verificação antes da entrega publicadas em `b14fa70`; legados sem hash confiável exigem decisão e remediação. |
| #282 | Recuperação de fila após reinício entregue e testada em laboratório. |
| #283 | API e interface de lote com acompanhamento individual entregues. |
| #284 | Testar remoção efetiva em PDFs textuais/digitalizados e níveis de acesso; Gemini real ainda pendente. |
| #285 | Modo empresarial opcional entregue; instalação e credenciais reais dependem de homologação. |

A entrega de hoje não garante LGPD, anonimização integral, criptografia em
repouso nem prontidão para uso empresarial. A recuperação de fila foi validada
em laboratório PostgreSQL e o modo empresarial é opcional (entrega `ff83ca1`). Usar
[o roteiro local](documentation/como-testar.md). Para operação futura:
[recuperação](documentation/operacao/recuperacao-operacional.md) e
[rollback](documentation/operacao/rollback-por-versao.md).

---

## Convenções mantidas

- Testes com pytest (backend/.venv), ruff check em `backend/`
- Migrações idempotentes no boot — não introduzir Alembic
- Commits em pt-BR sem acentos (padrão do histórico)
- Rodar `.venv/bin/pytest` a partir de `backend/` (rootdir correto)
