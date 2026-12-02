# Ensaio de rollback e restauração com PostgreSQL (#120, #160)

**Data:** 01/12/2026 (horário de Brasília).
**Referências:** versão atual `2cd296a3ff2dae90632092490003335fed4770c3`;
versão anterior `7c85e11063edba256b62afe164af03fef30f4323`.
Complementa o [ensaio anterior com SQLite](ensaio-rollback-restauracao.md),
a [estratégia de rollback](../operacao/rollback-por-versao.md) e o
[procedimento de recuperação](../operacao/recuperacao-operacional.md).

## Ambiente e isolamento

- Dois clusters PostgreSQL 16.2 independentes, com diretórios de dados,
  portas locais e pastas de uploads diferentes. Binários de laboratório
  fornecidos pelo pacote `pgserver` 0.1.4, sem alterar as dependências
  do SafeMask. O Compose do repositório especifica PostgreSQL 15:
  este ensaio não valida a imagem 15 ou a orquestração Docker.
- Duas árvores exportadas com `git archive`, sem modificar o código de
  execução ou configuração publicada. A anterior não possui a rota
  `/dashboard/conformidade` nem a tarefa de semeadura de demonstração.
  `git diff --name-only 7c85e11..2cd296a -- backend/app/models
  backend/app/database.py` não apresentou alterações. A compatibilidade
  de schema é limitada a esse par de revisões.
- Uma organização, uma equipe, três contas e dois PDFs textuais fictícios
  criados pela tarefa `app.tarefas.popular_demo` na versão atual.
  Scanner por regex; sem pesos NER ou chamadas Gemini. O segredo JWT e a
  senha de laboratório foram exclusivos do ensaio, não publicados nem
  incluídos nos artefatos. Nenhum dado ou serviço de produção foi usado.
- API real executada por `fastapi.testclient.TestClient` em processos
  separados, com SQLAlchemy/psycopg2 e PostgreSQL real (sem adaptação
  SQLite). PDFs abertos e renderizados com PDFium (`pypdfium2`).
  Os clusters foram encerrados depois do ensaio.

## 1. Simulação de rollback de código (Caso A)

Após a semeadura, executar a versão atual, encerrar o processo,
executar a revisão anterior com o mesmo banco e arquivos e, finalmente,
encerrar e retornar à revisão atual. Não recriar a massa durante o retorno.
A diferença de resposta da rota de conformidade confirma a troca funcional,
e não apenas uma troca de documentação ou testes.

| Verificação | Atual | Anterior | Retorno à atual | Restaurada |
| --- | --- | --- | --- | --- |
| `GET /` | 200 | 200 | 200 | 200 |
| Login líder, supervisor, membro; cargo correto | 3/3 | 3/3 | 3/3 | 3/3 |
| Vínculos usuário/equipe/cargo conferidos na base | 3/3 | 3/3 | 3/3 | 3/3 |
| Documentos da equipe listados, mesmos IDs | 2/2 | 2/2 | 2/2 | 2/2 |
| Originais do líder e censurados do membro abertos e primeira página renderizada | 4/4 | 4/4 | 4/4 | 4/4 |
| SHA-256 dos originais confrontado com banco; SHA-256 dos censurados igual à referência | OK | OK | OK | OK |
| Acesso a originais pelo membro | 403 | 403 | 403 | 403 |
| Parcial pelo membro (níveis 1 e 2) | 200/403 | 200/403 | 200/403 | 200/403 |
| Parcial pelo supervisor (níveis 1 e 2) | 200/200 | 200/200 | 200/200 | 200/200 |
| Auditoria líder e supervisor permitida; membro recusado | OK | OK | OK | OK |
| `GET /dashboard/conformidade` (líder) | 200 | 404 esperado | 200 | 200 |
| Eventos acumulados de auditoria | 15 | 28 | 41 | 54 |

A revisão anterior não disponibiliza o painel de conformidade; o `404`
nessa etapa é esperado em razão do histórico de código. As operações
centrais comparadas permaneceram funcionais. O teste não comprova
rollback de schema incompatível nem substitui o exercício no Compose.

## 2. Backup e recuperação em ambiente separado

Depois de encerrar os processos da API da etapa de rollback, foi
criado um dump PostgreSQL em formato customizado com `pg_dump -Fc`
e um arquivo `tar.gz` da pasta de uploads. SHA-256 dos dois artefatos
foi registrado e conferido antes do restauro. O segundo cluster tinha
um banco vazio; `pg_restore --exit-on-error` recuperou os objetos e
dados e os arquivos foram extraídos em outra pasta. Sem semeadura no
destino e sem sobrescrever uma base existente.

| Registros antes de abrir a API restaurada | Origem | Destino |
| --- | ---: | ---: |
| Organizações | 1 | 1 |
| Usuários | 3 | 3 |
| Equipes | 1 | 1 |
| Vínculos usuário/equipe | 3 | 3 |
| Documentos | 2 | 2 |
| Achados fictícios | 9 | 9 |
| Eventos de auditoria | 41 | 41 |
| Cargos | 3 | 3 |
| Políticas de nível personalizadas | 0 | 0 |
| Arquivos de documentos e versões (toda a pasta) | 7 | 7 |

O manifesto dos sete arquivos, com caminhos relativos e SHA-256, foi
idêntico nas duas pastas. As contagens de todas as nove tabelas conferiram.
Depois, a versão atual apontou para o segundo cluster e pasta restaurada:
passou pelas mesmas verificações da seção 1, incluindo logins, vínculos,
IDs, abertura e renderização dos PDFs, hashes e permissões. Foram
observados 13 novos eventos de auditoria, totalizando 54 no destino.
Não foi observada perda nos elementos comparados; não se mede RPO/RTO
operacional nem se garante integridade automática da aplicação (#280).

## 3. Reprodução

Em ambiente de laboratório exclusivo, preparar duas instâncias PostgreSQL
vazias (mesma versão), com `pg_dump`/`pg_restore` da mesma versão ou
compatíveis, dois diretórios de uploads vazios e dois exports de
código conforme os SHAs acima. Instalar dependências de desenvolvimento
em ambiente virtual, sem copiar `.env` de produção. As URLs de conexão
abaixo são variáveis de laboratório, não URLs do banco publicado.

1. Na versão atual, configurar `DATABASE_URL`, `SAFEMASK_PASTA_UPLOADS`,
   `SECRET_KEY` fictícia, `ENVIRONMENT=test` e
   `SAFEMASK_NIVEL_MIN_DESCENSURA=3` (padrão). A partir de `backend/`,
   carregar `from app.main import app` para criar schema e cargos;
   executar `python -m app.tarefas.popular_demo` uma única vez. Guardar
   somente no laboratório a senha temporária emitida.
2. Com `TestClient(app)`, autenticar as três contas de demonstração em
   `POST /auth/login` (`email`, `senha_hash`); validar o cargo retornado
   e usar o token de cada uma. Conferir vínculos em `usuario_equipe`
   juntamente com `usuario`, `cargo` e `equipe` e verificar que ambos
   os documentos listados por `GET /documentos/censurados` pertencem à
   equipe fictícia. Usar `GET /documentos/{doc_id}/original` para líder,
   `GET /documentos/censurados/{doc_id}/arquivo` para membro e
   `GET /documentos/{doc_id}/parcial` para membro/supervisor. Comparar
   SHA-256 do original com `documentos.hash_documento`, registrar IDs e
   hashes dos censurados e abrir/renderizar PDFs com PDFium. Verificar
   `GET /auditoria?team_id=...` para líder/supervisor e recusa ao membro.
3. Encerrar a API atual. Repetir o smoke test na revisão anterior e de
   volta à atual, sem semear novamente. Conferir a diferença esperada
   da rota `/dashboard/conformidade` e comparar todos os IDs e hashes
   ao registro inicial. Encerrar os processos da API.
4. Só então, com os processos de escrita parados, gerar, verificar e
   restaurar as cópias usando os comandos abaixo, após conferir que
   `ORIGEM_PG` e `DESTINO_PG` identificam bancos exclusivamente fictícios,
   independentes. `PASTA_ORIGEM`, `PASTA_DESTINO` e `BKP` são diretórios
   exclusivos do laboratório, o destino e a pasta de backup vazios.
   Nunca usar ou publicar dados/credenciais reais.

```bash
set -eu
umask 077
pg_dump --dbname="$ORIGEM_PG" --format=custom --no-owner --no-acl \
  --file="$BKP/banco.dump"
tar -czf "$BKP/arquivos.tar.gz" -C "$PASTA_ORIGEM" .
(cd "$BKP" && sha256sum banco.dump arquivos.tar.gz > manifesto.sha256)
(cd "$BKP" && sha256sum -c manifesto.sha256)
pg_restore --dbname="$DESTINO_PG" --exit-on-error --no-owner --no-acl \
  "$BKP/banco.dump"
tar -xzf "$BKP/arquivos.tar.gz" -C "$PASTA_DESTINO"
```

5. Antes de iniciar a API recuperada, comparar as contagens das nove
   tabelas e os manifestos de todos os arquivos por caminho relativo e
   SHA-256, usando `find . -type f -print0 | sort -z | xargs -0 sha256sum`
   dentro de cada pasta. Repetir o smoke test na versão atual apontando
   para o banco e pasta de destino, sem semeadura; conferir os resultados
   esperados da seção 1. Se qualquer etapa falhar, interromper e registrar
   a divergência. Não usar este laboratório para autorizar deploy.

## 4. Aceite do escopo observado

- [#120](https://github.com/Safe-Mask/SafeMask/issues/120): os três
  critérios mínimos foram demonstrados — restauro separado de PostgreSQL
  e arquivos; login, vínculo com equipes e abertura de PDFs restaurados;
  procedimento e resultado registrados nesta página.
- [#160](https://github.com/Safe-Mask/SafeMask/issues/160): simulação de
  rollback de código compatível e smoke test executados entre revisões
  realmente diferentes, com retorno à atual e preservação dos dados
  comparados. É um ensaio local da API; não equivale a mudança de release
  em produção.
- [#161](https://github.com/Safe-Mask/SafeMask/issues/161): o exercício
  foi pontual; não comprova periodicidade. #121, #100, #154, #156, #157
  e #159: manter validações operacionais, automação, monitoramento,
  retenção e expurgo separados. Não houve teste da interface no browser,
  Docker/PostgreSQL 15, OCR real em digitalizados, Gemini, fila persistente,
  recuperação de schema incompatível, disponibilidade contínua ou RPO/RTO.
