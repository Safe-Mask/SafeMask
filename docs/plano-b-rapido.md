# Plano B — caminho rápido (app já no ar)

> Objetivo: apresentar o SafeMask usando o que **já está deployado**, sem criar
> serviço ou banco novos. Documento de apoio para amanhã.

## 1. Estado atual (já funcionando)

| Item | URL / local |
| --- | --- |
| Landing page | https://safe-mask.vercel.app/ |
| Login do app | https://safe-mask.vercel.app/frontend/html/auth/login.html |
| Painel | https://safe-mask.vercel.app/frontend/html/dashboard.html |
| API (Render) | https://safemask-backend.onrender.com |
| Banco | PostgreSQL do Render (DATABASE_URL salva em `~/.config/safemask/render-db-url`) |

O backend no Render roda a branch `main` (produto web antigo) e **já tem**
PostgreSQL, migrações versionadas, lixeira/expurgo, retenção de auditoria,
comprovante, conformidade etc.

O branch `lucas` (client novo/redesign) **não é compatível** com essa API:
- `lucas` chama `/auth/trocar-senha` (não existe no backend atual);
- `lucas` chama `/dashboard/metricas` (o atual tem `/dashboard/overview`);
- `lucas` está ~80 commits atrás da `main`.

Por isso, neste plano, **não** mexer no backend atual e **não** apontar o client
novo para ele.

## 2. Antes de apresentar (checklist)

1. Acordar o backend (free tier dorme e demora 30–60 s no primeiro acesso).
2. Garantir contas de demonstração com senha conhecida.
3. Testar login como líder.
4. Abrir os documentos de demonstração e testar upload de 1 PDF.
5. Deixar o keep-alive ligado.
6. Ter um plano de emergência caso o backend caia.

## 3. Comandos

### 3.1 Acordar e checar a API

```bash
curl -sS -o /dev/null -w "HTTP %{http_code}\n" --max-time 120 https://safemask-backend.onrender.com/
curl -sS --max-time 120 https://safemask-backend.onrender.com/openapi.json -o /tmp/openapi.json -w "HTTP %{http_code}\n"
```

Esperado: `HTTP 200` nas duas. Se a primeira demorar, é o cold start; rode de novo.

### 3.2 Criar/atualizar contas e documentos de demonstração

No **Render Shell** do serviço `safemask-backend` (ou no container da API):

```bash
python -m app.tarefas.popular_demo --nova-senha
```

- Cria/atualiza a Organização Demonstração, a Equipe Demonstração e 3 contas.
- Cria 2 documentos fictícios já processados (tarja).
- **Imprime a senha no terminal** (só aparece ali; no banco fica o hash).
- Rodar de novo não duplica nada.

Contas:

| Conta | Cargo |
| --- | --- |
| `lider.demo@safemask.example.com` | líder (vê o original) |
| `supervisor.demo@safemask.example.com` | supervisor |
| `membro.demo@safemask.example.com` | membro |

Se não houver Render Shell no plano, usar as credenciais que a equipe já usa.

### 3.3 Keep-alive (evitar o spin-down)

Criar um monitor gratuito (UptimeRobot ou cron-job.org) apontando para:

```
https://safemask-backend.onrender.com/
```

Intervalo: 5–10 minutos. Ativar antes da apresentação.

## 4. Roteiro de demonstração (sugestão)

1. Abrir o login: https://safe-mask.vercel.app/frontend/html/auth/login.html
2. Entrar como **líder**.
3. Dashboard: painel de conformidade (dados protegidos, tarjas, acessos negados).
4. Documentos Censurados: abrir "Ficha cadastral (demo)", mostrar que CPF, RG,
   CNH, CEP, cartão e telefone estão cobertos e o protocolo não.
5. Baixar o **comprovante de anonimização**.
6. Novo Upload: enviar um PDF com dados fictícios.
7. Sair e entrar como **membro**: abrir o mesmo documento e mostrar que a
   descensura parcial é recusada quando o nível exige supervisor.
8. Entrar como **supervisor** e abrir **Auditoria**: mostrar a recusa registrada.

## 5. Riscos e contingência

- **Cold start:** primeira requisição pode levar 30–60 s. Aquecer antes.
- **Disco efêmero (free tier):** em restart/redeploy os PDFs somem, mas os
  registros ficam no Postgres. Se um download falhar, rode o seed
  (`popular_demo --nova-senha`) ou reenvie o PDF.
- **Login falhando:** confirmar o e-mail/senha do seed impresso no terminal; ou
  rodar o seed de novo com `--nova-senha`.
- **Backend fora do ar:** abrir a landing e explicar; se possível, usar o modo
  demonstração do client novo localmente (ver seção 7).

## 6. Não fazer

- Não trocar o backend atual para a branch `lucas`.
- Não apontar o client novo (`lucas`) para o backend atual.
- Não usar a `DATABASE_URL` atual em um serviço novo (pode misturar esquemas).

## 7. Emergência: modo demonstração local (sem backend)

Se a API cair e precisar mostrar as telas, rodar o client novo localmente em modo
demo (dados fictícios, 100% no navegador):

```bash
cd client
npm run build
npx vite preview --host
```

Abrir `http://localhost:4173/?demo=1`.

## 8. O que fazer quando o comando chegar amanhã

Frases de gatilho e ação esperada:

- **"rodar plano B"** → aquecer a API, checar `/` e `/openapi.json`, confirmar
  que está 200 e guiar o login.
- **"checar backend"** → rodar os curls da seção 3.1 e reportar status.
- **"preparar demo"** → lembrar de rodar o seed no Render Shell e validar as 3
  contas.
- **"deu erro <mensagem>"** → diagnosticar (cold start, CORS, login, arquivo
  ausente) e propor a correção.

Eu consigo rodar os curls/checagens daqui; o comando do seed (`popular_demo`)
precisa ser executado por você no Render Shell (eu não tenho acesso à sua conta).

## 9. Depois da apresentação (opcional)

Para mostrar a UI nova (`lucas`), montar um ambiente separado:

1. Banco novo no Render.
2. Web service novo a partir da branch `lucas` com `DATABASE_URL` novo,
   `ENVIRONMENT=production`, `SECRET_KEY`, `SAFEMASK_ADMIN_SENHA` e
   `FRONTEND_ORIGINS`.
3. Static site novo a partir de `lucas/client`.
4. Testar login/upload.

Sem tocar no ambiente atual que já está funcionando.
