# Como testar o SafeMask em 5 minutos

Roteiro para professores, colegas e avaliadores (trazido do PI-III, CAMPUSCEUB/SafeMask#232). Usa Docker com Compose e exclusivamente dados fictícios. A execução padrão foi validada anteriormente no CI; reproduzir localmente para o aceite da equipe. Não use banco nem arquivos de produção. Reserve portas livres e um computador ou VM de laboratório.

## 1. Subir (alguns minutos na primeira vez)

Com o [Docker Desktop](https://www.docker.com/products/docker-desktop/) aberto, na pasta do repositório:

```bash
docker compose -p safemask-demo up -d --build --wait
```

- Telas: <http://localhost:8080>
- API e documentação interativa: <http://localhost:8000/docs>

Portas ocupadas? Escolha outras, por exemplo `SAFEMASK_PORTA_WEB=8090 SAFEMASK_PORTA_API=8030 docker compose -p safemask-demo up -d --build --wait` (no PowerShell, defina as variáveis com `$env:` antes).

## 2. Criar os dados de demonstração (30 segundos)

```bash
docker compose -p safemask-demo run --rm api python -m app.tarefas.popular_demo
```

Use `run` (e não `exec`): ele passa pelo script de início do container. O comando cria a **Organização Demonstração**, a **Equipe Demonstração**, três contas fictícias e dois documentos já processados, e mostra a senha **só no terminal**:

| Conta | Cargo |
| --- | --- |
| `lider.demo@safemask.example.com` | líder (vê o original) |
| `supervisor.demo@safemask.example.com` | supervisor (parcial até o nível 2, auditoria) |
| `membro.demo@safemask.example.com` | membro (parcial até o nível 1) |

Rodar de novo não duplica nada. Esqueceu a senha? `--nova-senha` gera outra.

## 3. O que olhar (2 minutos)

1. **Entre como líder.** O dashboard mostra o painel de conformidade: dados protegidos por tipo, tarjas por mês e acessos negados.
2. **Documentos Censurados:** abra "Ficha cadastral (demo)". CPF, RG, CNH, CEP, cartão e telefone estão cobertos; o protocolo, não. Baixe o **comprovante de anonimização**.
3. **Novo Upload:** envie um PDF com texto totalmente fictício. Antes de salvar, a tela mostra os dados encontrados, mascarados: desmarque um, acrescente um trecho (um nome inventado) e envie.
4. **Entre como membro** e abra "Ficha cadastral (demo)" (Proteção média): a descensura parcial é recusada, porque o nível do documento exige supervisor. No "Contrato" (Básico), o membro recebe a parcial.
5. **Entre como supervisor** e abra **Auditoria**: as recusas do membro estão lá, com cargo, ação e resultado.

## 4. Desligar

```bash
docker compose -p safemask-demo down  # mantém banco, arquivos e segredo (volumes)
```

Não remova volumes (nem use `down -v`) em ambiente compartilhado. Confirme que está no projeto de demonstração antes de qualquer comando.

## Como funciona

- `db`: PostgreSQL 15, com os dados no volume `banco`.
- `api`: imagem de `backend/Dockerfile`, com Tesseract em português (PDF escaneado) e sem o NER. Arquivos no volume `dados` (`SAFEMASK_PASTA_UPLOADS=/dados/uploads`).
- A `SECRET_KEY` é gerada na primeira vez e guardada no volume `segredos`, separado dos arquivos. Nenhuma chave vem do repositório; em produção, informe `SECRET_KEY` pelo ambiente.
- `web`: nginx servindo as telas; o `config.js` aponta para a API da porta escolhida.
- O CI monta a imagem, sobe os três serviços, cria os dados de demonstração, faz login e confere que tudo continua lá depois de reiniciar a API (job `docker compose` em `.github/workflows/ci-backend.yml`).

## 5. Limites da demonstração e aceite

Não use cadastro, contratos, exames, fotos, PDFs ou dados reais de ninguém.
A senha gerada fica somente com os participantes e não deve ser fotografada
ou anexada ao GitHub. Exemplo de texto criado do zero: “Contrato DEMO-001 —
Pessoa Exemplo A — referência FICTICIA-001 — e-mail aluno@example.invalid”.
Para padrões reconhecíveis, use apenas dados sintéticos do seed do projeto,
não dados de pessoas existentes. O Compose padrão usa regex/validadores
e OCR (NER opcional não incluído), sem chamadas a IA externa. O experimento
opcional abaixo só aceita as amostras fixas do projeto.

Checklist para a equipe executar e registrar, em ambiente descartável:

| Verificação | Esperado |
| --- | --- |
| Telas e API local | páginas carregam, API responde e login fictício funciona |
| Documento demo e upload novo | versão tarjada gerada, revisão permite ajustar detecções |
| Upload em lote | PDFs fictícios com status individual; arquivo inválido recusado sem interromper os demais (#283) |
| Reinício em laboratório | lote pendente retoma o mesmo registro (#282); nunca forçar interrupção em produção |
| Dashboard | filtrar por equipe/período e exportar CSV/PDF |
| PDF exclusivamente digitalizado fictício | OCR encontra padrões da amostra; sem OCR, interromper o ensaio |
| Membro, supervisor, líder | permissões respeitam a equipe e o nível do documento |
| Auditoria | registra ações e recusas da equipe |
| Conteúdo tarjado | comparar visualmente; testar extração de texto e ausência de dados que deveriam ser ocultos (#284) |
| Gemini | modo experimental: não demonstrar como homologado sem smoke real e inspeção das tarjas (#86, #284) |

A [entrega de 02/12/2026](validacao/entrega-2026-12-02.md) registra a validação
local e a revisão publicada do modo empresarial, fila e relatórios.
A rodada posterior foi ensaiada com OCR português real nas amostras
fixas. A lacuna reproduzida em texto + imagem foi corrigida na
[rodada híbrida](validacao/rodada-pdfs-e-isolamento-2026-12-02.md):
inspecionar a prévia, tarjas e parcial em ambas as regiões. Tesseract
português é necessário também para páginas pesquisáveis com imagens
(inclusive logotipos). Cada execução do OCR tem prazo de 30 segundos. Se OCR ou mapeamento falhar, interromper; não
usar apenas extração de texto como prova. Arquivos gerados anteriormente
não se tornam seguros pela atualização do scanner.
Anote data, commit, ambiente, resultado e evidência sem tokens/segredos.
Em caso de falha, interrompa a apresentação da funcionalidade e registre a
pendência; não apresente como concluída. Veja a
[decisão de uso seguro do Gemini](decisoes/uso-seguro-gemini.md) e o
[plano de servidor](../PLANO_SERVIDOR.md).


## 6. Gemini experimental: somente em laboratório e com autorização

O roteiro acima **não precisa de Gemini**. Não habilite no Render, em
produção ou em instalação com dados reais. Com as dependências do backend
instaladas (veja o README), use uma pasta e banco de laboratório.

1. Revise os PDFs fixos em `backend/scanner/fixtures/` e confirme que a
   equipe concorda com o envio dessas amostras fictícias à API externa.
2. Configure no ambiente privado do processo backend (não em arquivo
   versionado, frontend ou comando contendo o valor da chave):

   | Variável | Valor |
   | --- | --- |
   | `ENVIRONMENT` | `development` ou `test` |
   | `SAFEMASK_GEMINI_DEMO` | `1` |
   | `SAFEMASK_GEMINI_CONFIRMAR_DADOS_FICTICIOS` | `SIM` |
   | `SAFEMASK_GEMINI_MODELO` | ID Gemini efetivamente disponível na conta autorizada |
   | `GEMINI_API_KEY` | segredo do servidor, obtido e configurado pelo responsável |

3. A partir de `backend/`, o comando abaixo faz uma chamada real ao
   provedor; execute **somente após aprovação explícita da equipe**, sem
   transcrever chave ou resposta de conteúdo:

   ```bash
   python -m scanner.gemini_demo smoke textual
   python -m scanner.gemini_demo smoke digitalizado
   ```

   Esse smoke testa HTTP e o contrato da resposta da API, não prova a
   irrecuperabilidade do PDF. Use a amostra fixa (não reexporte nem edite)
   e inspecione a análise/upload com o backend de laboratório. Para criar
   uma cópia sem sobrescrever outro arquivo:

   ```bash
   python -m scanner.gemini_demo copiar textual /tmp/safemask-ficticio.pdf
   ```

4. Confirme o mapeamento e a renderização das tarjas, a extração de texto,
   o PDF escaneado, as versões entregues para cargos distintos, o erro seguro
   quando quota ou modelo falhar e a ausência de conteúdo/chaves em logs.
   O achado Gemini obrigatório permanece marcado na revisão, mesmo se o cliente tentar ignorá-lo; o servidor impõe a proteção. O limite de comunicação total é 20 segundos, sem redirecionamentos.
   Não apresente Gemini como homologado se qualquer etapa falhar. Uma amostra
   com bytes diferentes usa somente o scanner local.
5. Desative o modo experimental e remova a credencial do ambiente quando
   terminar. Não converta esta autorização em permissão para dados reais.

No Compose padrão essas variáveis Gemini não são repassadas; não altere
uma instalação existente para ativar o experimento. A política de uso está
em [uso seguro do Gemini](decisoes/uso-seguro-gemini.md).
