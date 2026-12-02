# Recuperação operacional do SafeMask (#158)

**Referência:** main `4f50bd1`, 01/12/2026.
**Status:** runbook proposto, para teste em laboratório e aprovação do responsável.
Um [ensaio de recuperação isolado em SQLite](../validacao/ensaio-rollback-restauracao.md)
foi executado; não é evidência de backup configurado, periodicidade ou
restauração PostgreSQL concluída (#120, #154, #161).

## 1. O que recuperar

| Componente | Local no Compose | Fora do Compose |
| --- | --- | --- |
| Banco PostgreSQL 15 | serviço `db`, volume `banco` | banco indicado por `DATABASE_URL` |
| PDFs originais, tarjados e parciais | volume `dados`, pasta `/dados/uploads` | `SAFEMASK_PASTA_UPLOADS` (padrão `backend/uploads`) |
| Segredo de assinatura JWT | volume `segredos`, `/segredos/secret_key`, se gerado automaticamente | cofre/ambiente do servidor, nunca o Git |
| Configuração e código | commit e versão das imagens | release e configuração segura, sem copiar credenciais em log |

O banco guarda relacionamentos, achados, políticas e auditoria; uma cópia do
banco sozinho não reconstrói os PDFs. Calcular SHA-256 do backup e manter
manifesto com data UTC, commit, versões, contagens e responsável. Guardar o
segredo em área separada, com acesso restrito. O original ainda pode estar
legível no disco: proteger também cópias e mídia. Ver
[decisão de armazenamento](../decisoes/armazenamento-dos-arquivos.md).

## 2. Incidente: antes de recuperar

1. Nomear responsável operacional e de banco, registrar horário, sintomas e
   versão. Suspender novos uploads e acessos na instância afetada conforme
   autorização. Não tentar corrigir removendo volumes.
2. Preservar logs pertinentes sem conteúdo/segredos e, se seguro, tirar uma
   cópia forense dos dados afetados. Se houver suspeita de vazamento, não
   redistribuir o material; acionar o responsável de segurança.
3. Selecionar a última cópia íntegra anterior ao incidente. Registrar a perda
   estimada desde o backup (RPO observado) e hora de início (para RTO observado).
4. Restaurar primeiro em ambiente isolado, sem apontar para banco ou arquivos
   de produção nem expor serviços. Compare versões, volumes e infraestrutura.
   Confirmar autorização antes de substituir qualquer ambiente operacional.

## 3. Exercício de cópia coordenada (somente laboratório fictício)

Pré-requisitos: Docker/Compose, Bash (Linux, macOS ou WSL para redirecionamento
binário), disco com espaço, portas livres e acesso local. Execute na raiz do
repositório de referência. As credenciais padrão do Compose são exclusivamente
para laboratório. Não use nomes de projetos/volumes reais.

Prepare a origem fictícia e anote as credenciais demo sem registrá-las no
relatório. As portas abaixo devem estar disponíveis.

```bash
export SAFEMASK_PORTA_API=18000 SAFEMASK_PORTA_WEB=18080
docker compose -p safemask-lab-origem up -d --build --wait
docker compose -p safemask-lab-origem run --rm api python -m app.tarefas.popular_demo
docker compose -p safemask-lab-origem ps
```

Pelo navegador, verifique login e PDFs conforme [roteiro](../como-testar.md),
usando as portas do exercício. Aguarde fila e operações em andamento terminarem.
Pare somente API e web do laboratório para evitar alterações durante a cópia
(o PostgreSQL precisa ficar ativo para o dump).

```bash
umask 077
BKP="$(mktemp -d)"
docker compose -p safemask-lab-origem stop web api
docker compose -p safemask-lab-origem exec -T db pg_dump -U safemask -d safemask -Fc > "$BKP/banco.dump"
docker compose -p safemask-lab-origem run --no-deps --rm -T --entrypoint tar api -C /dados -czf - uploads > "$BKP/uploads.tgz"
test -s "$BKP/banco.dump" && test -s "$BKP/uploads.tgz"
docker compose -p safemask-lab-origem exec -T db pg_restore --list < "$BKP/banco.dump"
tar -tzf "$BKP/uploads.tgz" > "$BKP/lista-arquivos.txt"
(cd "$BKP" && sha256sum banco.dump uploads.tgz > SHA256SUMS)
git rev-parse HEAD > "$BKP/commit.txt"
docker compose -p safemask-lab-origem up -d --wait
```

Confira cada comando; qualquer falha invalida a cópia para uso como ponto de
recuperação. Em macOS, usar `shasum -a 256` se não houver `sha256sum`. Não
copiar arquivos de backup para o Git. A lista de arquivos e os manifestos
também são restritos. Em produção, planejar credenciais, criptografia da mídia,
retenção e backups externos à máquina, com janela coordenada de parada.
Para preservar sessões em recuperação autorizada, restaurar o segredo de
assinatura do cofre separado; não imprimir, incluir no dump nem compartilhar.
Se houver comprometimento, rotacionar deliberadamente (sessões serão invalidadas).
A prova de laboratório abaixo usa nova chave; o login deve funcionar de novo.

## 4. Exercício de restauração — projeto novo e separado

Certifique-se de que o projeto `safemask-lab-restauro` não existe, e use a mesma
release anotada no manifesto, em uma cópia isolada. Não execute sobre volumes
com dados, não use `--clean` nem comandos de exclusão.

```bash
(cd "$BKP" && sha256sum -c SHA256SUMS)
export SAFEMASK_PORTA_API=18001 SAFEMASK_PORTA_WEB=18081
docker compose -p safemask-lab-restauro up -d --wait db
docker compose -p safemask-lab-restauro exec -T db pg_restore --exit-on-error --no-owner --no-privileges -U safemask -d safemask < "$BKP/banco.dump"
docker compose -p safemask-lab-restauro build api
docker compose -p safemask-lab-restauro run --no-deps --rm -T --entrypoint tar api -C /dados -xzf - < "$BKP/uploads.tgz"
docker compose -p safemask-lab-restauro up -d --wait
```

Extraia somente o arquivo produzido e verificado no passo anterior. Não
restaure arquivos de fonte desconhecida. Para este exercício, não execute o
seed novamente no destino: isso esconderia a perda que se pretende detectar.

## 5. Validação e evidência

| Verificação | Aceite |
| --- | --- |
| Saúde do serviço | API em 18001 e telas em 18081; serviços saudáveis |
| Login e equipe | as três contas fictícias existentes entram e mantêm seus cargos |
| Documentos | mesma quantidade e nomes; abre a tarjada e as versões autorizadas |
| Integridade | compare SHA-256 do PDF original baixado com o hash registrado no banco; compare a mídia de cópia com o manifesto |
| Segurança | membro não abre original; tentativas não autorizadas recusadas; organização não cruza acessos |
| Auditoria | eventos anteriores recuperados e novo evento de acesso registrado |
| Desempenho | tempo de restauração e perda desde backup anotados |

Não considerar o ambiente pronto se um passo falhar: mantenha a instância
original preservada, investigue, escolha outra cópia e repita em novo ambiente.
Não promover ambiente de teste diretamente para produção. Ao finalizar o
laboratório, `docker compose -p safemask-lab-restauro down` preserva os volumes;
o mesmo para a origem. A limpeza de dados exige autorização explícita.

### Registro do exercício

- Data/hora UTC / operador / commit e imagem:
- Manifesto e horário do backup:
- Início e fim / RTO observado / RPO observado:
- Cada verificação: passou, falhou ou não executada; evidência fictícia:
- Pendências, ação corretiva e responsável:

**Status atualizado:** [ensaio de laboratório PostgreSQL 16.2](../validacao/ensaio-postgresql-rollback-restauracao.md)
realizou dump, restauração de banco e arquivos em instância separada e
verificou login, vínculos e PDFs, com evidência para #120. O roteiro
Docker/PostgreSQL 15 acima não foi executado. Rotina diária, alertas,
retenção e alta disponibilidade continuam em issues próprias.
