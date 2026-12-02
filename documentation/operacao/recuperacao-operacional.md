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

## 6. Ferramenta de cópia e monitoramento (#154 / #156 / #118)

O utilitário `scripts/backup_coordenado.py` prepara um dump no formato custom
do PostgreSQL e um arquivo tar.gz de **todos os uploads**, com manifesto
SHA-256. Recusa diretórios de destino não privados, arquivos não regulares,
links simbólicos/físicos e falhas do dump. A cópia só aparece no diretório
definitivo após a geração dos dois artefatos e do manifesto.

Em uma máquina autorizada com `pg_dump` compatível com o servidor, configure
`PGHOST`, `PGDATABASE`, `PGUSER`, `PGPORT` (se necessário) e autenticação
via cofre ou arquivo `.pgpass` privado; nunca coloque credenciais no comando,
no repositório ou nos logs. Use um disco privado separado da origem.

**Somente após suspender e confirmar todos os escritores e a fila**:

```bash
umask 077
python scripts/backup_coordenado.py criar \
  --uploads /caminho/autorizado/uploads --destino /caminho/privado/backups \
  --confirmar-pausa-escritas
python scripts/backup_coordenado.py monitorar \
  --destino /caminho/privado/backups --max-horas 26
```

O monitor verifica idade, tamanho e SHA-256 da cópia mais recente. Ambos os
comandos emitem JSON com resultado e código de saída 0 (sucesso) ou 1
(falha), sem credenciais ou conteúdo. Um agendador autorizado deve capturar
falhas e encaminhar alertas para o responsável; não imprimir o dump ou o
manifesto em um canal público. O utilitário não suspende/resume a API, não
configura cron, não envia alertas externos e não faz exclusão nem restauração.

A validação automatizada usa um executável fictício de dump para verificar
a orquestração, tar/manifesto reais, adulteração e recusa de links/falhas.
O ensaio PostgreSQL anterior está registrado na seção 5. Em 02/12/2026, o utilitário foi executado em PostgreSQL 16.2 descartável: 11 tabelas e 34 linhas, além de dois PDFs, restaurados com SHA-256 idênticos; confirmação ausente e conexão inválida recusadas. Para aceitar a rotina diária, ainda é necessário configurar janela, cópia externa criptografada, retenção e monitoramento no ambiente homologado. O dump não pede senha interativa e tem timeout padrão de 7200 segundos (ajustável por --timeout-segundos).

## 7. Ensaio recorrente do laboratório (dados fictícios)

`scripts/ensaio_backup_postgresql.py` automatiza o ensaio completo do fluxo de
cópia e restauração: cria um PostgreSQL descartável com senha efêmera e porta
local em **127.0.0.1**, sem herdar conexão, segredo ou `.env` do ambiente
real; inicializa o SafeMask, cria duas organizações e um documento fictício
com original e versão censurada; encerra a API de origem; executa a ferramenta
de backup e monitoramento; restaura em outro banco vazio e uma pasta distinta;
compara contagem e SHA-256 do conjunto de linhas de cada tabela e de cada
arquivo e verifica login, download censurado e isolamento entre organizações.
Também valida a recusa de backup sem confirmação, de conexão inválida,
manifesto inválido e backup desatualizado. O ensaio remove somente o seu
cluster e seus arquivos temporários ao terminar.

Em Linux, como usuário **não root**, com binários servidor/cliente da mesma
versão do PostgreSQL e com as dependências de desenvolvimento do backend:

```bash
python -m pip install -r backend/requirements-dev.txt
python scripts/ensaio_backup_postgresql.py --pg-bin /usr/lib/postgresql/16/bin
```

A saída é uma linha JSON com resultado, fase em caso de falha, contagens e
indicadores de validação, sem senhas, conteúdo, dumps ou nomes de documentos.
Código de saída 0 indica êxito e 1 indica falha. Nenhum artefato de banco
ou PDF é enviado ao GitHub.

O workflow `.github/workflows/ensaio-backup.yml` oferece execução manual (Actions
→ Ensaio de backup PostgreSQL → Run workflow) e **agendamento opt-in
desativado por padrão**. Somente após autorização para ensaios periódicos
fictícios, um mantenedor pode definir a variável de repositório
`SAFEMASK_BACKUP_CI_ENABLED=true` em Settings → Secrets and variables →
Actions → Variables. Para desativar, remova a variável ou defina `false`.
A janela versionada é diária às 06:00 UTC; alterar o cron no workflow exige
revisão do repositório. Uma execução com falha registra a anotação do job e um
resumo local; não envia e-mail, mensagem, webhook nem dados de usuários.
A periodicidade do ambiente real não depende deste workflow.

**Limites:** este procedimento melhora a validação de #154, #118, #156 e #161,
mas não instala backup, monitoramento ou alta disponibilidade da produção.
Antes de operar com dados reais, é necessário aprovar a janela, a suspensão e
drenagem verificável de todos os escritores, credenciais restritas, destino
privado e cópia externa criptografada, retenção de backups, responsável e
canal de alertas, RPO/RTO e frequência de restauração em ambiente separado.
Siga o procedimento de restauração da #120 e não trate o sucesso do
laboratório como prova de recuperação ou disponibilidade da produção.

## 8. Modelos versionados de agendamento local (#118, #154, #156, #161)

Todos os arquivos de [modelos de backup](modelos-backup/) têm a extensão
`.example`: são exemplos **não instalados nem ativados**. O agendamento
do laboratório mais abaixo não precisa de credenciais, dados nem serviços
de produção. Não executar modelos reais em ambiente compartilhado antes
da homologação e autorização da operação.

### 8.1. Ensaios diários fictícios e alerta local

O wrapper `scripts/rotina_backup_laboratorio.py` roda exclusivamente o
ensaio da seção anterior, sem aceitar URL de banco, uploads ou destino
de backup real. O agendamento exige uma pasta privada existente e um
marcador de opt-in com o conteúdo exato `somente-laboratorio` seguido de
uma quebra de linha, ambos pertencentes à conta que executará a rotina.
Sem marcador, ou com permissões inseguras, a execução é recusada. O
ensaio inicializa e encerra os seus escritores antes de criar a cópia.

Em um ambiente **local, fictício e autorizado**, com o PostgreSQL 16 e
as dependências Python da seção 7, por exemplo:

```bash
umask 077
mkdir -m 700 "$HOME/safemask-estado-lab"
printf 'somente-laboratorio\n' > "$HOME/safemask-estado-lab/habilitado"
python scripts/rotina_backup_laboratorio.py executar \
  --estado "$HOME/safemask-estado-lab" --pg-bin /usr/lib/postgresql/16/bin
python scripts/rotina_backup_laboratorio.py monitorar \
  --estado "$HOME/safemask-estado-lab" --max-horas 26
```

Há somente um registro local de estado, `ultima-execucao.json`, sem
identificadores, hash de documento, segredos ou caminhos do ensaio.
Cada tentativa marca a execução em andamento e após a conclusão troca
atomicamente o registro por êxito ou falha. Uma falha posterior não é
mascarada por um êxito antigo. Uma interrupção deixa estado em andamento,
que o monitor recusa. A trava local impede dois ensaios simultâneos.
O monitor dá saída JSON e código 1 na ausência de sucesso recente,
status inválido, falha ou idade acima do máximo configurado. Não lê
nem restaura cópias reais.

Os modelos `safemask-backup-lab.*` e `safemask-monitor-lab.*` ilustram um
ensaio diário 06:00 UTC e verificação 07:00 UTC. O mantenedor autorizado
deve revisar caminhos, usuário dedicado sem privilégios, pasta privada e
horário no `OnCalendar`, copiar as unidades sem o sufixo `.example` e
habilitar explicitamente os timers **somente no laboratório**. Os timers
não funcionam sem a configuração local e o opt-in; remover o marcador
impede novas execuções. Os exemplos de pasta do sistema correspondem a
`/var/lib/safemask-backup-lab` e precisam ser provisionados com modo
0700 e marcador 0600, ambos pela conta dedicada.

`OnFailure` aponta para `safemask-backup-alerta@.service`: o erro vai
apenas para o journal/syslog local, além do código de saída e status
da unidade. Sem instalar as unidades, a saída JSON e o código de saída
também permitem monitorar pela ferramenta de operação escolhida.
Não há envio de email/webhook nem instalação automática de serviços.

### 8.2. Caminho de operação real — implantação ainda pendente

Os modelos `safemask-backup-real.*` e `safemask-monitor-real.*`
descrevem o serviço diário e um monitor independente. Não existe
adaptador genérico seguro de pausa: a topologia, todas as fontes de
escrita, fila, ingressos, credenciais, autorização e janela de cada
instalação precisam ser conhecidos. Antes de qualquer instalação:

- Confirmar inventário de escritores (APIs, workers, tarefas, expurgos,
  scripts, outros hosts e acessos administrativos), banco e pasta de
  uploads autorizados. Aprovar janela, duração máxima, RPO/RTO,
  responsável, retenção, cópia externa criptografada e destino privado
  separado da origem. O exemplo real não faz catch-up em outro horário.
- Prover conta de serviço com privilégio mínimo e credenciais
  configuradas fora do repositório (`/etc/safemask/backup.env` em modo
  restrito pelo administrador, `PGHOST`, `PGDATABASE`, `PGUSER`,
  `PGPORT` e autenticação via arquivo `.pgpass` privado). Ajustar
  caminhos reais do modelo; não copiar credenciais para o journal.
- Implementar e homologar **`/usr/local/sbin/safemask-janela-backup`**,
  adaptador da instalação. Recebe após `--` o comando de backup
  *sem* confirmação. Deve obter exclusividade da janela no conjunto de
  hosts, bloquear novas escritas, esperar/drenar as em andamento e
  verificar a ausência de todos os escritores autorizados. Deve manter
  a exclusividade durante o dump e a cópia dos uploads. Só **depois**
  dessa verificação positiva é que o adaptador pode acrescentar
  `--confirmar-pausa-escritas` e executar o comando. Se não puder
  confirmar ou manter a exclusividade, abortar sem publicar backup.
  Uma variável de ambiente, um horário no cron ou um arquivo de
  marcador não são provas de quiescência.
- O adaptador também deve garantir retomada dos serviços em sucesso,
  falha ou sinal, bem como refletir falhas da cópia e da retomada no
  código de saída. Homologar **`/usr/local/sbin/safemask-retomada-backup`**
  como fallback do `ExecStopPost`: idempotente, restrito à própria
  janela/lease e incapaz de liberar bloqueio de outra execução. Correlacionar
  o identificador de invocação do systemd (`INVOCATION_ID`) ao lease
  persistente do site; se não pertence à invocação, não liberar. Ensaiar
  timeout e falha parcial. Sem os adaptadores específicos aprovados,
  a unidade real não deve ser instalada; a CLI não tem como verificar
  externamente todos os escritores.
- Validar em homologação o backup e a restauração completa em ambiente
  separado antes de avançar para dados reais (#120). Revisar com
  `systemd-analyze verify` as unidades adaptadas. Somente o responsável
  aprovado cria `/etc/safemask/backup-producao.habilitado` e habilita os
  timers da implantação. Não passar `--confirmar-pausa-escritas`
  diretamente a cron/timer.
- Acompanhar a falha de cada tentativa nas unidades e no alerta local
  (`journalctl -u safemask-backup-real.service`,
  `journalctl -t safemask-backup`) e a idade/integridade das cópias
  no monitor passivo. O monitor não substitui o alerta da tentativa:
  um backup anterior ainda recente pode passar mesmo que o atual
  tenha falhado. Definir quem reage, em quanto tempo e como escalonar.

**Aceite:** o agendamento fictício, a recuperação e os sinais de falha
podem ser validados sem tocar o ambiente real. Os modelos reais ainda
dependem de adaptadores, configuração, periodicidade autorizada,
alertas recebidos pelo responsável e ensaios de recuperação da instalação.
Até lá, #118, #154, #156 e #161 não demonstram uma operação de produção
ativada; #98 (alta disponibilidade) e #83 (epic de infraestrutura)
também não são encerrados por esse laboratório.
