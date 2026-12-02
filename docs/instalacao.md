# Instalacao do servico SafeMask (desktop/on-premise)

Produto: 1 instalacao = 1 empresa. O servidor da empresa roda o servico
central (`safemask_service.exe`); o cliente Tauri (Usuarios) conversa com
ele na rede interna. Nada sai da maquina da empresa: banco e arquivos
moram no servidor, o original nunca sai do servidor, e o cliente recebe so
os PDFs tarjados correspondentes ao nivel da equipe dele.

## 1. O que instalar no servidor

1. `safemask_service/` (saida do PyInstaller, `backend/safemask_service.spec`)
   em uma pasta dedicada, por exemplo `C:\SafeMask\`.
2. Tesseract-OCR 5.x com o idioma `por`
   (https://github.com/UB-Mannheim/tesseract/releases).
   Instale no caminho padrao (`C:\Program Files\Tesseract-OCR`) — o servico
   procura nesse caminho; sem ele, PDFs sem camada de texto falham.
3. (Opcional) NSSM para rodar o exe como servico do Windows:
   `nssm install SafeMask "C:\SafeMask\safemask_service\safemask_service.exe"`.

O pacote ja inclui SQLite e o modelo NER (`safemask-ner`). Nao ha
dependencia de Docker ou de banco Postgres.

## 2. service.yaml (opcional)

O `service.yaml` pode ser criado ao lado do exe para ja subir tudo pronto:

```yaml
# Pasta de rede onde caem os documentos da empresa (o scanner digitaliza aqui).
pasta_base: "C:/SafeMask/inbox"
# Porta da API na rede interna.
porta: 8000
# Equipe que recebe a ingestao automatica da pasta base.
equipe_padrao: "Documentos da empresa"
# Intervalo entre varreduras completas da pasta (segundos).
intervalo_watch: 10
```

Sem esse arquivo o servico sobe com os padroes (pasta base desligada,
porta 8000) e a pasta pode ser escolhida direto no app pelo admin (secao
3.1). O app grava a escolha no mesmo `service.yaml` sem reiniciar o
servico. Valores invalidos sao ignorados com aviso no log — o boot nunca
quebra por causa do yaml. Em cada campo vale tambem a variavel de ambiente
correspondente (`SERVICE_PASTA_BASE`, `SERVICE_PORTA`,
`SERVICE_INTERVALO_WATCH`, `SERVICE_EQUIPE_PADRAO`), que sobrepoe o yaml.

## 3. Primeiro acesso (admin)

No primeiro boot, com o banco ainda sem usuarios, o servico cria:

- A organizacao unica (1 instalacao = 1 empresa);
- O admin provisorio `admin@safemask.example.com` com senha temporaria
  aleatoria de 16+ caracteres, impressa somente no log do primeiro boot;
- A equipe `Documentos da empresa` (nome de `service.yaml`) com o admin
  como lider, que recebe a ingestao da pasta base E recebe os docs
  subidos manualmente pelo client.

Enquanto a senha provisoria nao for trocada, TODA chamada fora de
`/auth/*` responde `403 {"detail": "Troque a senha..."}`. O client mostra
a tela de troca de senha no primeiro uso. O aviso so aparece na instalacao nova (seed idempotente).

## 3.1 Escolher a pasta pelo app

Depois do login, o admin (cargo lider) abre **Configurações** no topo do
client e clica em **Escolher pasta**. O seletor nativo devolve o caminho
local, o servico valida, grava `pasta_base` no `service.yaml` e sobe o
watch na hora, sem reiniciar. A tela mostra o estado real:

- **Monitorando**: watch ativo, intervalo e ultimo ciclo;
- **Watch parado** / **Não configurada**: motivo da falha e como corrigir;
- **Escanear agora**: forca um ciclo imediato sem esperar o intervalo.

Na tela **Documentos** aparece a pasta monitorada e a lista se atualiza
sozinha a cada 5s enquanto o watch estiver ativo (inclusive sem documentos
pendentes). O caminho escolhido e local ao servico: no MVP, app e servico
rodam na mesma maquina.

> Para dev/teste, defina `SAFEMASK_ADMIN_SENHA` antes do primeiro boot
> para criar o admin com uma senha conhecida em vez da aleatoria do log.

## 4. Pasta base

- Cada PDF que cair nela (qualquer subpasta) e ingerido automaticamente:
  validado (magic bytes + tamanho), copiado para o storage do servico e
  enviado para o mesmo fluxo de scan dos uploads manuais.
- Nada e reingerido por engano: dedupe por hash do conteudo (inclusive
  documentos ja arquivados).
- Nao-PDF e PDF vazio/corrompido sao ignorados com aviso no log uma vez
  por nome de arquivo.
- A empresa mantem o controle da pasta: subir documento NAO toca o
  arquivo la — apagar/mover e decisao do admin.

## 4.1 Chave de cifragem do original (backup obrigatorio)

No primeiro boot o servico cria `chave_original.key` ao lado do exe (ou no
caminho de `SAFEMASK_CHAVE_ARQUIVO`, se definido). Todo PDF em `originais/`
e gravado cifrado (Fernet: AES128-CBC + HMAC-SHA256); o plaintext so existe
temporariamente durante o scan/entrega.

- **Faca backup da chave junto do banco.** Sem ela, os originais cifrados
  sao ilegiveis e nao ha recuperacao possivel.
- O boot migra automaticamente originais em texto puro de instalacoes
  anteriores para o formato cifrado (idempotente; roda antes do servico).
- O arquivo tem permissao `0600` onde o SO permite. No Windows, proteja a
  pasta do servico com ACL e mantenha a chave fora do compartilhamento de
  rede.
- Se a chave for trocada/perdida, o log acusa `OrigemIlegivel` ao tentar
  abrir o documento; restaure o backup em vez de gerar outra.

## 5. Verificando a instalacao

`http://<ip-do-servidor>:8000/docs` deve abrir. Com o admin logado no
client, o `overview` da equipe mostra os arquivos ingeridos; o log do
servico lista `Ingerido da pasta: <arquivo> -> doc_id=N` por documento.
O menu **Painel** mostra documentos por nivel/status, acessos negados e
top tipos (somente para quem audita ao menos uma equipe).

## 6. Client Tauri (usuarios)

Source em `client/` (Vite + TypeScript + Tauri 2). Para gerar o exe do
client numa maquina com Rust + WebKitGTK (Linux) ou MSVC/WebView2 (Windows):

```
cd client
npm install
npm run tauri build     #saida: client/src-tauri/target/release/bundle/
```

No primeiro uso o client pede a URL do servico (ex. `http://srv-empresa:8000`),
valida contra `/auth/me` e so entao pede login. O admin provisorio logo com
`admin@safemask.example.com` + senha do log e e obrigado a trocar a senha no
mesmo exe.

Para conhecer o produto sem servidor, use **Entrar em modo demonstracao** na
tela de primeiro uso (ou abra o Vite com `?demo=1`). O modo demo roda dentro do
proprio app, com dados ficticios, sem backend e sem frontend web separado.

Para testar o fluxo completo localmente (Linux/macOS/WSL), rode:

```bash
scripts/dev_local.sh
```

O script sobe o backend em `http://127.0.0.1:8000`, cria a pasta de teste
`.dados/inbox` e, se ainda nao existir, um `backend/service.yaml` apontando
para ela. Usa `SAFEMASK_ADMIN_SENHA` (padrao `SafeMask123!` em banco novo) e
abre o client Tauri. Coloque PDFs em `.dados/inbox` ou escolha outra pasta em
**Configurações → Escolher pasta** (a escolha fica gravada no `service.yaml`).

No client, alem dos downloads censurado/parcial:

- **Documentos**: lider/supervisor enviam varios PDFs de uma vez para uma
  equipe; a lista mostra o status da fila (`Na fila`, `Processando`,
  `Concluido`, `Erro`) e se atualiza sozinha enquanto houver pendencia ou
  enquanto o watch da pasta monitorada estiver ativo;
- **Painel**: metricas das equipes auditaveis (documentos por nivel/status,
  acessos negados por acao, top tipos de dado). Membro comum recebe 403.
- **Equipes/Auditoria**: criam equipes/membros/cargos/politicas e exportam
  a auditoria em CSV.

## 7. Base de dados

SQLite em `backend/safemask.db` (padrao do produto), sempre na maquina da
empresa. Nao existe banco hospedado nem envio de documentos para nuvem; a base
de documentos de origem e a `pasta_base` configurada pela propria empresa no
`service.yaml`. Se ela quiser instituir Postgres mais tarde, o mesmo servico
aceita a variavel `DATABASE_URL` (Postgres) sem mudanca de codigo.

## 8. Checklist manual de aceite (Fase 4)

Estes passos exigem uma maquina Windows com Rust/WebView2 e nao rodam no CI:

- [ ] Gerar `safemask_service.exe` (PyInstaller) e `SafeMask.exe` (Tauri);
- [ ] Instalar em VM Windows, apontar `pasta_base` para um share de rede e
      confirmar ingestao + cifra do original;
- [ ] Abrir 2 clients (admin e membro de outra equipe), validar downloads,
      status da fila, metricas e eventos de auditoria;
- [ ] Fazer backup de `chave_original.key` e testar a recuperacao do servico.
