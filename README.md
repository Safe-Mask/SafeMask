<div align="center">

<h1 align="center">SafeMask</h1>

> Projeto acadêmico desenvolvido no **CEUB (Centro Universitário de Brasília)** para a disciplina **Projeto Integrador III** do curso **Ciência da Computação**.

**Software de compliance de documentos on-premise**

O SafeMask é o intermediário dos documentos da empresa: o serviço fica no
servidor da empresa, monitora a pasta base, detecta dados sensíveis com IA
local e entrega a versão censurada adequada ao nível/cargo de quem solicita.
O documento original nunca sai do servidor.

</div>

---

[![Python](https://img.shields.io/badge/Python-3.12-blue?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009485?logo=fastapi&logoColor=white)](https://www.fastapi.tiangolo.com/)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-FF6F20?logo=python&logoColor=white)](https://www.sqlalchemy.org/)
[![Tauri](https://img.shields.io/badge/Client-Tauri-orange?logo=tauri&logoColor=white)](https://tauri.app/)
[![JWT](https://img.shields.io/badge/JWT-Auth-000000?logo=json-web-tokens&logoColor=white)](https://jwt.io/)

## Como funciona

```
[Servidor da empresa]                        [Desktops]
FastAPI + SQLite (.exe)          <- HTTP ->  Client Tauri (~10 MB)
Watch da pasta base → fila →                 login → pedir documento
scan (NER local + regex) →                   → recebe versão tarjada
coordenadas no banco                         conforme seu cargo
Original cifrado, nunca exposto              admin: config + auditoria
```

1. **Ingestão** — o admin aponta a pasta base na rede; o serviço monitora
   (`watchdog`) e ingere qualquer PDF novo (dedupe por hash)
2. **Scan** — uma única vez por documento: NER local + regex localizam os
   dados sensíveis; coordenadas, tipo e nível mínimo de acesso ficam fichados
   no banco (`DadoSensivel`)
3. **Entrega** — quem pede recebe só as versões que seu cargo enxerga
   (reconstrução por coordenadas, com cache por nível); a IA não roda no download
4. **Auditoria** — todo pedido (concedido ou negado) registra quem, o quê e
   qual versão recebeu

## Deploy (ambiente no ar)

| Item | URL |
| --- | --- |
| Landing page | https://safe-mask.vercel.app/ |
| App (login) | https://safe-mask.vercel.app/frontend/html/auth/login.html |
| Painel | https://safe-mask.vercel.app/frontend/html/dashboard.html |
| API | https://safemask-backend.onrender.com |
| Docs da API | https://safemask-backend.onrender.com/docs |

O ambiente atual roda o produto web da branch `main`: frontend estático no
Vercel + API no Render + PostgreSQL. Para criar/atualizar as contas e os
documentos de demonstração, rode no Render Shell do serviço da API:

```bash
python -m app.tarefas.popular_demo --nova-senha
```

Roteiro de apresentação e contingência: [`docs/plano-b-rapido.md`](docs/plano-b-rapido.md).

## Demo local na rede (Plano A)

Para apresentar sem depender da nuvem, o notebook sobe o backend e o client
na **mesma origem** (o backend serve o client), com SQLite e pasta monitorada
locais:

```bash
scripts/plan_a_local.sh
```

O script gera PDFs de exemplo, cria o admin (`admin@safemask.example.com`) e
imprime a URL da rede local para a plateia abrir no navegador. Para começar
do zero: `scripts/plan_a_local.sh --reset`.

Passo a passo, hotspot, firewall e contingência:
[`docs/plano-a-local.md`](docs/plano-a-local.md).

## Estrutura do projeto

```
backend/            Serviço (FastAPI) — objeto da fase atual
├── app/            core (fila, autorizacao, config), models, routes, schemas
├── scanner/        Detector local: regex + validadores + NER (safemask-ner)
└── tests/          331 testes pytest
scripts/            e2e, gerador de PDF de exemplo
documentation/      Relatórios e checklist de sprints
client/             Client desktop (Tauri) — Fase 2 do planejamento
```

Arquitetura, estrutura, regras de acesso e fases:
[`estrutura_logica.md`](estrutura_logica.md)

## Desenvolvimento

```bash
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements.txt requirements-dev.txt
.venv/bin/pytest          # roda da raiz backend/ (rootdir correto)
.venv/bin/ruff check .
.venv/bin/uvicorn app.main:app --reload
```

Banco: SQLite por padrão (`DATABASE_URL` opcional para PostgreSQL).

Fluxo local completo (backend + client Tauri + pasta monitorada):

```bash
scripts/dev_local.sh
```

O script usa `.dados/inbox`, sobe a API em `http://127.0.0.1:8000` e cria o
admin `admin@safemask.example.com` com a senha de dev `SafeMask123!` (apenas
em banco novo; troca obrigatória no primeiro acesso). Também é possível
escolher outra pasta em **Configurações** dentro do app.

IA local (opcional no dev): `pip install -r requirements-ia.txt` — sem elas o
scanner roda em modo regex-only (veja `backend/scanner/scanner.py`).

## Endpoints principais

| Área | Rotas |
|---|---|
| Auth | `POST /auth/login`, sessão JWT, troca de senha |
| Documentos | `POST /documentos/upload/lote`, `GET /documentos/{id}`, `GET /documentos/{id}/parcial` (versão por nível), `GET /documentos/{id}/original` (nível 3+) |
| Configuração | `GET /configuracao`, `PUT /configuracao/pasta-base`, `POST /configuracao/escanear` |
| Equipes | CRUD de equipes, membros, cargos, política de níveis |
| Auditoria | `GET /auditoria`, export CSV |

Documentação interativa: `http://localhost:8000/docs` com o serviço rodando.

## Conformidade LGPD

- Dados sensíveis localizados automaticamente (NER treinado pelo projeto, 100% offline)
- Entrega por nível de acesso com trilha de auditoria formal
- Originais sob controle do serviço e (Fase 3) criptografados em disco
- Nenhum dado sai da rede da empresa: tudo on-premise
