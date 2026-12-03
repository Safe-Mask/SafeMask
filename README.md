<div align="center">

<p align="center">
   <img src="frontend/images/safemask-logo-transparente.png" alt="SafeMask" width="72" /><br>
   <h1>SafeMask</h1>
</p>

> Projeto acadêmico desenvolvido no **CEUB (Centro Universitário de Brasília)** para a disciplina **Projeto Integrador III** do curso **Ciência da Computação** .

**Proteção Inteligente de Dados Sensíveis com IA**

Detecte e censure informações em PDFs para reduzir riscos de exposição. Projeto acadêmico em validação; não certifica conformidade com a LGPD nem garante detecção integral.

[![Python](https://img.shields.io/badge/Python-3.12-blue?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009485?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-FF6F20?logo=python&logoColor=white)](https://www.sqlalchemy.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Neon](https://img.shields.io/badge/Neon-Database-92E7DD?logo=postgresql&logoColor=white)](https://neon.tech/)
[![Vercel](https://img.shields.io/badge/Vercel-Deploy-000000?logo=vercel&logoColor=white)](https://vercel.com/)
[![JWT](https://img.shields.io/badge/JWT-Auth-000000?logo=json-web-tokens&logoColor=white)](https://jwt.io/)
[![Cobertura](https://img.shields.io/badge/cobertura-88%25-brightgreen)](#testes-automatizados)

</div>

---

## Acesso Rápido

| Serviço no ambiente local | URL |
| --- | --- |
| Frontend (Docker Compose) | http://localhost:8080 |
| Backend | http://localhost:8000 |
| API Docs | http://localhost:8000/docs |
| Banco | PostgreSQL 15 (volume local do Compose) |

O roteiro recomendado para a demonstração é [Como testar](documentation/como-testar.md).
A distribuição em servidor próprio é a direção indicada em [PLANO_SERVIDOR.md](PLANO_SERVIDOR.md).
As configurações históricas de Render/Vercel/Neon ainda existem no repositório; a disponibilidade dos serviços externos não foi verificada nesta revisão.

---

## �📖 Índice

- [Acesso Rápido](#acesso-rápido)
- [Visão Geral](#-visão-geral)
- [5W do Projeto](#-5w-do-projeto)
- [Stack Tecnológico](#-stack-tecnológico)
- [Estrutura do Projeto](#-estrutura-do-projeto)
- [Instalação Local](#-instalação-local)
- [API Endpoints](#-api-endpoints)
- [Desenvolvimento](#-desenvolvimento)
- [Conformidade LGPD](#-conformidade-lgpd)

---

## 🎯 Visão Geral

SafeMask é uma plataforma full-stack especializada em proteção de dados sensíveis que permite:

- **Usuários**: Registrar-se, fazer login seguro e gerenciar seus documentos
- **Equipes**: Criar, entrar e gerenciar suas equipes
- **Processamento de Documentos**: Upload e armazenamento seguro de arquivos
- **Detecção de Dados Sensíveis**: Identificação automática de informações confidenciais
- **Censura Automática**: Mascaramento inteligente de dados sensíveis
- **Autenticação JWT**: Sistema robusto com tokens JWT e bcrypt
- **Privacidade**: Recursos que podem apoiar medidas de proteção de dados; o uso real exige validação técnica e jurídica.

---

## 📌 5W do Projeto

| 5W | Resposta |
|----|----------|
| **What (O quê?)** | O SafeMask é uma plataforma web que detecta e censura automaticamente dados sensíveis em documentos usando IA. |
| **Why (Por quê?)** | Para reduzir riscos de vazamento de informações confidenciais, proteger dados pessoais e apoiar a conformidade com a LGPD. |
| **Who (Quem?)** | Usuários, equipes e organizações que precisam armazenar, analisar, compartilhar ou tratar documentos com informações sensíveis. |
| **Where (Onde?)** | Ambiente web em servidor da empresa; para demonstração, frontend, FastAPI e PostgreSQL via Docker Compose local. |
| **When (Quando?)** | Durante o fluxo de upload, análise, armazenamento e compartilhamento de documentos, especialmente antes de disponibilizar arquivos a terceiros. |

---

## 🛠️ Stack Tecnológico

### Backend
- **FastAPI 0.115** (Framework web assíncrono)
- **Python 3.12** (Linguagem principal)
- **SQLAlchemy 2.0** (ORM)
- **PostgreSQL 15** (local via Compose; compatibilidade com URL PostgreSQL externa)
- **JWT assinado + bcrypt** (autenticação e hash de senha, não criptografia dos PDFs)
- **Pydantic 2.0** (Validação de dados)

### Frontend
- **HTML5** (Estrutura)
- **CSS3** (Estilização responsiva)
- **JavaScript Vanilla** (Interatividade) 

### Deployment
- **Docker Compose**: PostgreSQL, API e nginx para as telas.
- **Render/Vercel/Neon**: caminhos históricos, não necessários para a demonstração local.

---

## 📁 Estrutura do Projeto

```text
SafeMask/
├── README.md
├── PLANO_SERVIDOR.md
├── docker-compose.yml
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt, requirements-dev.txt, requirements-ia.txt
│   ├── app/        # API, modelos, autorização, armazenamento e tarefas
│   ├── scanner/    # detecção local, OCR e tarjas
│   ├── tests/      # testes automatizados
│   └── tests_interface/
├── frontend/       # HTML, CSS e JavaScript
├── documentation/  # roteiro, decisões e guias operacionais
├── docker/
├── scripts/
└── index.html
```

---

## Escopo da entrega e Gemini

**Detecção local:** o scanner usa regex, validadores
e OCR Tesseract; NER local é opcional quando pesos e dependências estão
instalados. O Compose padrão não inclui NER nem chamadas externas.

**Modo experimental:** adaptador experimental Gemini via API (#86),
desativado por padrão, exclusivo para os dois PDFs fictícios versionados
do projeto. Fora das amostras exatas, utiliza-se o scanner local, sem
envio ao provedor. Não habilitar em produção. O serviço exige configuração
explícita no servidor e credencial autorizada; não há modelos nem chaves
pré-configurados. O aceite real depende de teste autorizado da API e das
tarjas; respostas simuladas não comprovam a disponibilidade do provedor.

Veja a [decisão de uso seguro do Gemini](documentation/decisoes/uso-seguro-gemini.md)
e o [roteiro da demonstração](documentation/como-testar.md) para instalar,
configurar e validar em laboratório. Nunca envie dados pessoais, documentos
de clientes ou segredos para a demonstração.

A recuperação de fila (#282), a interface de lote (#283) e o modo empresarial
opcional (#285) foram entregues anteriormente: veja o
[relatório da entrega](documentation/validacao/entrega-2026-12-02.md).
Desde a publicação `b14fa70`, há integridade dos novos artefatos e verificação
do original antes de entregar (ver
[operação de integridade](documentation/operacao/integridade-documentos.md)).
A aprovação de desmascaramento é uma condição adicional opcional, sem
superar o RBAC existente, agora também disponível na tela de descensura
(ver [API de aprovação](documentation/api/aprovacao-desmascaramento.md)).
Criptografia em repouso (#132) ainda não é aplicada. O [inventário somente leitura](documentation/operacao/inventario-integridade.md)
prepara a avaliação do legado (#280). A correção de PDFs híbridos combina
camada textual e OCR nas páginas com texto e imagens (#88, #284), com
recusa quando a leitura/mapeamento falha. O telefone em página híbrida
recebe tarja opaca para prevenir sobreposição de conteúdo; máscaras fixas
de CPF e e-mail não reproduzem caracteres reais. Os achados obrigatórios
da amostra Gemini ficam marcados na revisão e também são impostos no servidor.
Não atesta cobertura geral nem corrige retroativamente documentos processados.
Remediação do legado e aceite completo da remoção continuam pendentes.
Veja a [validação da rodada](documentation/validacao/rodada-pdfs-e-isolamento-2026-12-02.md).

---

## 🚀 Instalação Local

> **Atalho com Docker (5 minutos):** com o Docker Desktop aberto, `docker compose -p safemask-demo up -d --build --wait` sobe Postgres, API e telas (telas em `http://localhost:8080`, API em `http://localhost:8000`), e `docker compose -p safemask-demo run --rm api python -m app.tarefas.popular_demo` cria contas, equipe e documentos fictícios, com a senha mostrada só no terminal. Roteiro completo em [`documentation/como-testar.md`](documentation/como-testar.md).

> Use um ambiente local descartável e dados fictícios. Não conecte a demonstração ao banco de produção.

### Pré-requisitos

- Docker com Compose (caminho recomendado, inclui Python, PostgreSQL e OCR no ambiente).
- Para instalação manual: Python 3.12, pip, PostgreSQL 15 e Tesseract com idioma português para PDFs digitalizados.

### Passo 1: Clone o repositório

```bash
git clone https://github.com/Safe-Mask/SafeMask.git
cd SafeMask
```

### Passo 2: Configure o Banco de Dados

**Opção A: PostgreSQL externo (ambiente de teste separado, opcional)**

1. Acesse [https://neon.tech/](https://neon.tech/)
2. Crie uma conta gratuita
3. Crie um novo projeto
4. Copie a **Connection String**: `postgresql://user:password@host/database?sslmode=require`

**Opção B: PostgreSQL Local (para Desenvolvimento)**

```bash
# Com Docker:
docker run --name safemask-postgres \
  -e POSTGRES_PASSWORD=senha_de_teste \
  -e POSTGRES_USER=usuario_de_teste \
  -e POSTGRES_DB=safemask_db \
  -p 127.0.0.1:5432:5432 -d postgres:15

# Ou instale PostgreSQL localmente
```

### Passo 3: Configure o Backend

```bash
cd backend

# Crie ambiente virtual
python -m venv venv

# Ative o ambiente
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

# Instale dependências
# Base (igual ao deploy):
pip install -r requirements.txt

# ATENÇÃO: para rodar a rede neural (NER) localmente, instale também as
# dependências de IA. Elas ficam separadas de propósito: no Render Free
# (1 GB de disco) só a base é instalada, sem NER; regex, validadores e
# OCR (quando instalado) continuam disponíveis.
# Detalhes em backend/requirements-ia.txt e backend/scanner/scanner.py.
# pip install -r requirements-ia.txt

# Crie arquivo .env
# Windows:
type nul > .env
# macOS/Linux:
touch .env
```

**Configure o .env com as variáveis obrigatórias para PostgreSQL e assinatura JWT:**

```env
DATABASE_URL=postgresql://usuario_de_teste:senha_de_teste@localhost:5432/safemask_db
SECRET_KEY=gere-uma-chave-aleatoria-forte-aqui
```

**Para gerar uma SECRET_KEY segura:**

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

**Opcional — pasta dos arquivos:** por padrão, os PDFs (originais e tarjados) ficam em `backend/uploads`, resolvido a partir do código, e não da pasta de onde a API é iniciada. No servidor, aponte para o disco de dados, fora da pasta do código, para que uma nova versão não apague os arquivos:

```env
SAFEMASK_PASTA_UPLOADS=/srv/safemask/uploads
```

Caminho relativo parte de `backend/`. Os arquivos são localizados pelo nome dentro dessa pasta, então mover a pasta inteira não exige alterar o banco. Detalhes em `documentation/decisoes/armazenamento-dos-arquivos.md`.

**Opcional — retenção da trilha de auditoria (LGPD):** os registros de `log_auditoria` mais antigos que o prazo são apagados automaticamente, quando a API sobe e depois uma vez por dia.

```env
AUDITORIA_RETENCAO_DIAS=365          # padrão 365; nunca menos de 180 (Marco Civil da Internet, art. 15)
AUDITORIA_EXPURGO_INTERVALO_HORAS=24 # padrão 24; 0 desliga o agendamento
```

Para rodar o expurgo na hora: `python -m app.tarefas.expurgar_auditoria` (de dentro de `backend/`). Detalhes em `documentation/decisoes/retencao-da-auditoria.md`.

Não reutilize segredos de exemplo. Nunca versionar `.env`, tokens ou chaves. No Compose, a chave JWT pode ser gerada no volume `segredos`; fora do desenvolvimento, configure uma chave forte pelo ambiente.

**Teste o Backend:**

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- API em: `http://localhost:8000`
- Swagger Docs: `http://localhost:8000/docs`
- ReDoc: `http://localhost:8000/redoc`

> O scanner carrega a IA automaticamente quando existem os pesos em
> `backend/scanner/safemask-ner/model.safetensors`. Sem os pesos, ele degrada
> para regex, validadores e OCR (quando instalado), sem NER — comportamento do Compose padrão.

### Passo 4: Configure o Frontend

No deploy (Vercel) a raiz do site é a **raiz do repositório**: o landing
`index.html` e as páginas do app ficam em `/frontend/html/...`. Para o ambiente
local replicar isso e o CORS funcionar, sirva a raiz do repositório (não a
pasta `frontend/`):

```bash
# Da raiz do repositório:
python -m http.server 8080 --bind 127.0.0.1

# Ou use Live Server do VS Code na raiz do repositório (porta 5501 etc.)
```

Frontend em: `http://localhost:8080` — e o login em
`http://localhost:8080/frontend/html/auth/login.html`

> O `frontend/js/config.js` aponta para `http://localhost:8000` quando o
> hostname é localhost, e para `https://safemask-backend.onrender.com` em
> produção. Em desenvolvimento o backend aceita qualquer porta de
> localhost/127.0.0.1 via CORS.

### Regras do upload

O arquivo é conferido pelo conteúdo antes de qualquer gravação (`backend/app/core/uploads.py`). A tela de envio mostra o motivo da recusa ("Envio recusado: ...").

| Situação | Resposta |
| --- | --- |
| Extensão que não é `.pdf` | 400 |
| Arquivo vazio | 400 |
| Conteúdo que não começa com `%PDF-` | 400 |
| PDF corrompido ou incompleto | 400 |
| PDF protegido por senha | 400 |
| Acima de `MAX_UPLOAD_BYTES` (padrão 20 MB) | 413 |

### Revisão das tarjas antes de salvar

Depois de escolher o arquivo, a tela **Novo Upload** chama `POST /documentos/analisar`, que roda a mesma detecção do envio **sem gravar nada** e devolve os dados encontrados **mascarados** (só a forma e os 2 últimos caracteres; 4 no cartão; e-mail substituído integralmente por `**@**`, conforme RF-019). A pessoa desmarca o que não é dado pessoal e acrescenta trechos que a detecção não pegou, como um nome (até 20, de 3 a 120 caracteres, tipo `MANUAL`, nível 3). O envio (`POST /documentos/upload`, campos `ignorar` e `trechos_extras`) aplica os ajustes, e a trilha de auditoria ganha o evento `revisar_tarjas`, com o detalhe só de contagens. O envio em lote (`/documentos/upload/lote`) continua sem revisão.

### O que a detecção reconhece

| Tipo | Como | Nível padrão |
| --- | --- | --- |
| CPF, CNPJ (inclusive o alfanumérico da IN RFB 2.229/2024) | formato e dígito verificador | 3 e 1 |
| CNH | 11 dígitos depois de "CNH" ou "habilitação", com dígito verificador | 3 |
| Cartão de pagamento | grupos 4-4-4-4 (ou 4-6-5) ou 13 a 19 dígitos depois de "cartão", conferido pelo algoritmo de Luhn | 3 |
| CEP (tipo `ENDERECO`) | `00000-000`, `00.000-000` ou 8 dígitos depois de "CEP" | 1 |
| Data de nascimento | só a data depois de "data de nascimento", "nascido(a) em", "DN:", "nasc."; a data precisa existir e não estar no futuro. `SAFEMASK_DETECTAR_DATAS=1` volta ao modo antigo (toda data) | 2 |
| RG, telefone, e-mail, processo, CNS, CID-10, CRM | como antes | — |

As telas usam avisos e janelas de confirmação do próprio site (`frontend/js/avisos.js`), e não as caixas do navegador (`alert`/`confirm`).

---

## 💻 Desenvolvimento

### Backend com Reload Automático

```bash
cd backend
venv\Scripts\activate  # Windows
# ou
source venv/bin/activate  # macOS/Linux

uvicorn app.main:app --reload
```

### Frontend com Live Server

```bash
# Da raiz do repositório (somente em desenvolvimento local):
python -m http.server 8080 --bind 127.0.0.1
```

### Database Operations

```bash
# No terminal da pasta backend (venv ativado)
python

# Dentro do Python, somente em banco fictício de laboratório:
from app.database import SessionLocal
from app.models.usuario import Usuario

with SessionLocal() as session:
    print(session.query(Usuario).count())
```

---

### Testes automatizados

De dentro de `backend/`:

```bash
python -m pytest -q --cov=app --cov=scanner
ruff check app scanner tests
```

A cobertura de `app/` e `scanner/` estava em **88%** em 11/11/2026; o CI publica a tabela no resumo de cada execução, e o selo no topo deste README é atualizado à mão.

**Teste de interface.** `backend/tests_interface/` abre um navegador (Playwright) e percorre o fluxo principal: login, Novo Upload com a revisão das tarjas, Documentos Censurados (detalhes, "Fechar detalhes", nome longo), confirmação de exclusão e página da equipe, como líder e como membro. Ele sobe a própria API (com SQLite) e as telas em portas livres, com banco e pasta temporários, e roda num job próprio do CI (`interface (Playwright)`). Fica fora da suíte normal (`testpaths`), e localmente roda assim:

```bash
python -m playwright install chromium
SAFEMASK_TESTE_INTERFACE=1 python -m pytest tests_interface -v
```

No PowerShell, defina `$env:SAFEMASK_TESTE_INTERFACE=1` antes. Para usar o Edge já instalado em vez de baixar o Chromium, `SAFEMASK_UI_NAVEGADOR=msedge`.

---

## 🔐 Segurança

### Implementado

- ✅ Hash de Senhas: Bcrypt + passlib
- ✅ JWT: Tokens com expiração de 120 minutos
- ✅ CORS: Middleware configurado
- ✅ Consultas do ORM SQLAlchemy; o uso de ORM não é garantia contra todas as formas de injeção.

### Recomendações para Produção

1. **Gere SECRET_KEY forte**
   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

2. **Use HTTPS sempre**

3. **Valide os limites de login** e proteções de rede antes de publicar (há limite de tentativas no backend).

4. **Configure logs** adequados

5. **Planeje backups coordenados** do banco, dos PDFs e dos segredos, com teste de restauração: [guia operacional](documentation/operacao/recuperacao-operacional.md).

6. **Mantenha dependências atualizadas**
   ```bash
   pip install --upgrade -r requirements.txt
   ```

---

## 🚀 Deploy

> As instruções de cloud abaixo descrevem o fluxo legado; o alvo atual é servidor próprio. Não publique a `main` para testar documentação: existe um workflow de deploy no push para essa branch. Para publicação controlada e reversão, consulte [estratégia de rollback](documentation/operacao/rollback-por-versao.md).

### Frontend (Vercel)

**Referência histórica; não executar para a demonstração local.**

**Pré-requisitos:**
- Conta em [Vercel.com](https://vercel.com/)
- Repositório GitHub

**Passos:**

1. **Após aprovação e validação da release**, integrar as mudanças pelo fluxo acordado pela equipe. Qualquer push para `main` pode disparar o deploy.

2. **Acesse Vercel Dashboard**
   - [https://vercel.com/dashboard](https://vercel.com/dashboard)
   - Clique em "New Project"
   - Selecione seu repositório SafeMask

3. **Configure Deploy**
   - **Framework**: "Other"
   - **Root Directory**: raiz do repositório (`./`) — o `index.html` (landing) vive na raiz e as páginas do app em `frontend/html/`
   - **Build Command**: deixe em branco
   - **Output Directory**: deixe em branco (site estático, sem build)

4. **Deploy!**
   - Seu frontend está em: `https://safe-mask.vercel.app`

**Atualizações automáticas:** Qualquer push para `main` redeploya (workflow
`.github/workflows/vercel-merge.yml`).

> A URL do backend em produção é resolvida automaticamente por
> `frontend/js/config.js`: `localhost`/`127.0.0.1` → `http://localhost:8000`;
> qualquer outro hostname → `https://safemask-backend.onrender.com`. Não é
> preciso configurar `REACT_APP_API_URL` (o frontend não usa variáveis de
> ambiente).

### Backend (Render.com — legado)

**Pré-requisitos:**
- Conta em [Render.com](https://render.com/)
- Repositório GitHub

**Passos:**

1. **Criar Web Service a partir do Blueprint**
   - Dashboard → "New +" → "Blueprint"
   - Conectar GitHub e selecionar o repositório SafeMask
   - O `render.yaml` na raiz define tudo: `rootDir: backend`, build
     `pip install -r requirements.txt`, start
     `uvicorn app.main:app --host 0.0.0.0 --port $PORT` e os pacotes apt
     (`tesseract-ocr`/`tesseract-ocr-por`) para o OCR.

2. **Environment Variables** (definidas no dashboard do Render)
   ```
   DATABASE_URL=postgresql://seu_usuario:senha@host/banco?sslmode=require
   SECRET_KEY=sua-chave-secreta-super-segura
   ```

3. **Deploy**
   - Backend em: `https://safemask-backend.onrender.com`
   - Toda alteração no `render.yaml` exige "Sync" do Blueprint no dashboard.

### Conectar Frontend ao Backend

Não é preciso editar nada manualmente: `frontend/js/config.js` escolhe a URL
por hostname (ver acima).

---

## 📋 Conformidade LGPD

O SafeMask é um protótipo acadêmico de apoio à proteção de dados. A
autenticação, autorização por equipe/cargo, mascaramento e auditoria são
controles técnicos existentes; não demonstram, por si só, conformidade legal.

- **Não há garantia de anonimização irreversível** para todos os PDFs. A revisão
  humana, o teste de remoção efetiva do conteúdo e o tratamento de falhas são necessários.
- **Criptografia em repouso não comprovada**: os PDFs originais e derivados são
  guardados em arquivos locais. O SHA-256 identifica o original; o campo
  `chave_criptografica` não comprova cifragem. JWT e bcrypt têm outras finalidades.
- **Retenção da trilha de auditoria (implementada, #99)**: os registros de quem fez o quê
  ficam guardados por um prazo configurável (padrão 365 dias, piso técnico de 180) e
  depois são apagados automaticamente. A retenção dos documentos e dos demais dados
  ainda não tem prazo automático.
- Consentimento, retenção dos demais dados, direitos do titular, portabilidade, segurança de
  backups e adequação do tratamento exigem avaliação antes de uso real.
- Na apresentação utilizar apenas dados fictícios. Para Gemini, seguir a
  [decisão de uso seguro](documentation/decisoes/uso-seguro-gemini.md).

### Documentação técnica para revisão

- [Hierarquia de usuários e permissões (#122)](documentation/decisoes/hierarquia-usuarios.md)
- [Inventário e diferenças das tabelas (#101)](documentation/decisoes/diferencas-tabelas.md)
- [Recuperação operacional (#158)](documentation/operacao/recuperacao-operacional.md)
- [Rollback por versão (#162)](documentation/operacao/rollback-por-versao.md)
- [Esquema JSON proposto para logs (#146)](documentation/decisoes/esquema-logs-json.md)
- [Retenção da trilha de auditoria (#99)](documentation/decisoes/retencao-da-auditoria.md)
- [Validação local de issues e achado de segurança (#284)](documentation/validacao/issues-validacao-dezembro.md)
- [Evidências de RBAC e perfis por equipe (#235, #87)](documentation/validacao/rbac-perfis-e-equipes.md)
- [Perfil de índices e consultas críticas (#213)](documentation/validacao/indices-e-consultas.md)
- [Ensaio de rollback e recuperação local (#160, #161)](documentation/validacao/ensaio-rollback-restauracao.md)

---

## 🤝 Contribuindo

1. Faça um Fork
2. Crie uma branch (`git checkout -b feature/MinhaFeature`)
3. Commit (`git commit -m 'Add MinhaFeature'`)
4. Push (`git push origin feature/MinhaFeature`)
5. Abra um Pull Request

---

## 📝 Licença

MIT License - veja [LICENSE](LICENSE)

---

## 📞 Suporte

Abra uma issue no GitHub para suporte.

---

## 👥 Equipe Scrum

- **[Marcelo Honda Kobayashi](https://github.com/MarceloKobayashi)** - Product Owner
- **[Lucas Vieira Porto](https://github.com/Lucas-vporto)** - Developer
- **[Dimitri Cinnanti](https://github.com/DimitriSCinnanti)** - Scrum Master
- **[Paulo Henrique Paniago](https://github.com/Paulohspaniago)** - Developer
- **[Gabriel Bernardo Alves](https://github.com/Alves56)** - Developer
- **Victor Oleskovicz** - 

---

<div align="center">

**Desenvolvido com 🔒 e ❤️ para proteção de dados**

[⬆ Voltar ao Topo](#-safemask)

</div>
