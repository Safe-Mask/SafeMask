# Evidências de controle de acesso por equipes (#235, #87)

**Data:** 01/12/2026 · **Referência:** main `0549447`.
**Escopo:** documentação e validação isolada da implementação existente.
Nenhuma alteração nas regras de autorização, schema, telas ou configuração
operacional. Complementa a [hierarquia de usuários](../decisoes/hierarquia-usuarios.md)
e a [matriz de acesso](../decisoes/matriz-de-acesso.md); não as substitui.

## 1. Modelo de autorização (RBAC)

RBAC (*Role-Based Access Control*) associa permissões a papéis. No SafeMask,
o papel é atribuído por vínculo usuário/equipe (`usuario_equipe.cargo_id`).
A organização limita o escopo, a equipe determina o vínculo efetivo,
e o nível de segurança do documento define o cargo mínimo. Um cargo em
outra equipe não concede permissão para o documento solicitado.

A identidade mostrada na interface não é uma autorização global.
As verificações precisam ser executadas no servidor em cada operação.
A lógica atual está em `backend/app/core/autorizacao.py` e nas rotas
`equipes.py`, `documentos.py` e `auditoria.py`.

| Operação | Membro | Supervisor | Líder | Fora da equipe |
| --- | --- | --- | --- | --- |
| Listar documentos e ver censurados da equipe | Sim | Sim | Sim | 404 nas rotas documentais |
| Acessar original, no limiar padrão 3 | Não | Não | Sim | 404 |
| Acessar parcial | Nível documental 1 | Níveis 1–3 | Níveis 1–4 | 404 |
| Consultar auditoria da equipe | Não | Sim | Sim | Sem acesso ao escopo solicitado |
| Adicionar/remover membro ou alterar seu cargo | Não | Não | Sim | Sem acesso |
| Ler política de níveis | Sim | Sim | Sim | Sem acesso |
| Editar política de níveis | Não | Não | Sim | Sem acesso |

A linha de acesso parcial considera a configuração padrão; líder recebe
o original quando atinge o nível mínimo do original. Uma política de
tipo de dado também influencia as tarjas de uma versão parcial.
A integridade da censura depende de validações adicionais (#284); não
confundir autorização de acesso com remoção irreversível de dados.

## 2. Evidência executada

Suíte focalizada em SQLite temporário, ambiente de teste, dois tenants
fictícios, sem envio de e-mails ou conexão com banco publicado. Resultado
de 01/12/2026: **155 casos aprovados, zero falhas, zero skips** (10,53 s).

| Arquivo de teste em `backend/tests/` | Casos aprovados | Verificação principal |
| --- | ---: | --- |
| `test_matriz_acesso.py` | 82 | matriz por cargo, versão, equipe, nível documental e configuração |
| `test_autorizacao.py` | 11 | vínculo efetivo e decisão de acesso |
| `test_acesso_documentos_equipe.py` | 3 | documentos de membros distintos e recusa fora da equipe |
| `test_membros_equipe.py` | 9 | inclusão e remoção de membros, isolamento, último líder |
| `test_alterar_cargo.py` | 7 | alteração auditável e proteção do último líder |
| `test_isolamento_organizacao.py` | 12 | isolamento organizacional, cadastro e gestão |
| `test_politica_niveis.py` | 7 | políticas de nível da equipe |
| `test_auditoria_consulta.py` | 7 | consulta e filtros no escopo permitido |
| `test_migracao_organizacao.py` | 17 | schema e backfill de organização em SQLite |
| **Total** | **155** | **0 falhas e 0 skips** |

Comando executado a partir de `backend/`, em cópia local com dependências
de desenvolvimento instaladas:

```bash
lab="$(mktemp -d)"
TMPDIR="$lab" SAFEMASK_PASTA_UPLOADS="$lab/uploads" \
  ENVIRONMENT=test SECRET_KEY=chave-ficticia-exclusiva-suite \
  python -m pytest -q \
  tests/test_matriz_acesso.py tests/test_membros_equipe.py \
  tests/test_alterar_cargo.py tests/test_isolamento_organizacao.py \
  tests/test_acesso_documentos_equipe.py tests/test_autorizacao.py \
  tests/test_politica_niveis.py tests/test_auditoria_consulta.py \
  tests/test_migracao_organizacao.py
```

## 3. Checklist de aceite complementar

- [x] Papéis membro, supervisor e líder representados por vínculos.
- [x] Acesso aos documentos condicionado à equipe e ao nível.
- [x] Gestão de equipe restrita, com proteção do último líder.
- [x] Recusas e alterações de cargo auditadas nos cenários testados.
- [x] Isolamento entre organizações e testes de alteração de perfil.
- [ ] Demonstração da interface completa em navegador e PostgreSQL.
- [ ] Confirmar escopo de categorias da tabela de grupos (#187).
- [ ] Configurar administrador e entrada de empregados da instalação (#285).
- [ ] Comprovar cobertura efetiva da censura (#284).

## 4. Correspondência com o backlog

- [#235](https://github.com/Safe-Mask/SafeMask/issues/235): estrutura RBAC
  de times demonstrada pela implementação e por testes. Candidata a aceite
  da entrega existente; a issue não contém critérios adicionais de aceite.
- [#87](https://github.com/Safe-Mask/SafeMask/issues/87): a funcionalidade
  de perfis e permissões existe e recebeu evidências adicionais; a frente
  de grupos/categorias #187 ainda está aberta. Os itens #168, #190 e #191
  estão fechados no GitHub. Revisar o escopo remanescente antes de encerrar
  o item agregador.
- #285 é uma mudança de cadastro e administração empresarial; não está
  contemplada pela presente validação, nem pode ser considerada resolvida
  pela mera existência de grupos.

Não houve testes sobre usuários ou arquivos de produção.
