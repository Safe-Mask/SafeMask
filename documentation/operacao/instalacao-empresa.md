# Instalação empresarial dedicada (#285)

Por padrão o SafeMask mantém o modo multi-tenant: cada cadastro público cria uma organização. Para uma instalação de **uma única empresa**, configure o modo empresarial em um banco vazio antes do primeiro boot. Ele cria organização, equipe inicial e primeiro líder (administrador inicial), sem senha fixa e sem cadastro público.

## Primeiro boot

Configure no ambiente privado da API, nunca em código ou arquivos versionados:

| Variável | Valor |
| --- | --- |
| `SAFEMASK_MODO_EMPRESA` | `true` |
| `SAFEMASK_EMPRESA_NOME` | Nome da empresa |
| `SAFEMASK_ADMIN_NOME` | Nome do responsável inicial |
| `SAFEMASK_ADMIN_EMAIL` | E-mail válido do responsável |
| `SAFEMASK_ADMIN_SENHA` | Senha exclusiva gerada pelo operador, mínimo 12 caracteres e máximo 72 bytes (bcrypt) |
| `SECRET_KEY` | Segredo JWT exclusivo, persistido entre reinícios |
| `DATABASE_URL` | PostgreSQL vazio e dedicado |

O Compose repassa as cinco variáveis `SAFEMASK_*` da configuração privada. Proteja o acesso ao ambiente do container: administradores locais podem inspecioná-lo. Não registre senha ou tokens em logs, issues ou histórico do shell.

O bootstrap recusa configuração incompleta e banco não vazio, sem adotar usuários existentes nem promovê-los. Não apague uma base para contornar a recusa. A migração de dados existentes exige análise separada. Depois do primeiro boot, confira o login e retire `SAFEMASK_ADMIN_SENHA` do ambiente de implantação, recriando o container da API sem apagar volumes. O marcador `instalacao_empresa` persiste no banco e impede reabrir cadastro público, mesmo se a flag de modo for removida. Reinícios não redefinem senha; use o fluxo normal de recuperação.

## Funcionários

1. O líder abre a equipe e escolhe **Gerar convite**, informando o e-mail da pessoa.
2. Envia o código pessoal de 24 horas por canal seguro (não há e-mail automático).
3. A pessoa abre a tela normal de cadastro, informa nome, e-mail e senha próprios e cola o **Convite da empresa**.
4. A conta nasce como membro da equipe na mesma organização. O líder pode promover membros a supervisores ou líderes pelo seletor já existente.

A API verifica assinatura, expiração, e-mail, tenant/equipe, liderança atual e versão de senha do emissor. O convite nunca define o cargo inicial, não autentica a API e não pode ser reutilizado enquanto a conta existir. Não vai à URL, armazenamento persistente do navegador nem trilha de auditoria: apenas a ação `convite_empresa` e identificadores do líder/equipe são registrados. Se vazar, a troca de senha do emissor invalida os convites anteriores.

## Verificação local

Em ambiente fictício, a partir de `backend/`, rode `python -m pytest tests/test_instalacao_empresa.py -q`. Os testes SQLite cobrem bootstrap, recusa de configuração insegura, persistência do modo, três perfis, menor privilégio, isolamento, expiração, reutilização e interfaces. PostgreSQL/Compose e interação real no navegador devem ser validados antes de implantação real. Nenhuma configuração foi ativada em produção.
