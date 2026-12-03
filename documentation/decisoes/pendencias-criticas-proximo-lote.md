# Pendências de segurança que exigem decisão antes de implantação

**Status: decisões operacionais pendentes.** Revisão de 02/12/2026 sobre
`b14fa70`; as entregas parciais não substituem aceite da equipe. O objetivo é evitar fechar issues aparentando segurança que o
sistema não fornece. Não usar dados reais durante os ensaios.

## Integridade (#280, #90, #81)

O RN-005 da Especificação de Requisitos exige comparação do hash de ingestão
com o arquivo entregue. Hash do original não prova integridade da tarja,
e fingerprint temporário da lixeira não prova a proveniência anterior.

A implementação publicada preserva digest confiável do original e dos
novos censurados, nomes exclusivos e verifica bytes antes da entrega (migration
010). A versão parcial é regenerada de snapshot do original verificado. Ver
[integridade](../operacao/integridade-documentos.md).
Para versões legadas, inventariar sem abrir dados ao operador: o digest
confiável deve vir de uma cópia de referência autorizada ou de reprocessamento
revisado com original cujo SHA-256 já confere. Recalcular hash de uma tarja
antiga sem referência independente não prova que ela estava íntegra.

**Decisão necessária:** janela de homologação e recuperação dos legados;
compatibilidade temporária claramente marcada como não verificada ou bloqueio
de entrega até remediação. Não prometer simultaneamente verificação integral
e disponibilidade de arquivo sem origem comprovada.

## Chaves e criptografia em repouso (#89, #106, #107, #131–#135, #132, #80)

RNF-005 exige criptografia dos documentos em repouso (AES-256). A coluna
`chave_criptografica` existente não é chave de cifragem: contém hash de valores
de referência. Não transformar hash ou segredo JWT em chave de documentos.

Proposta técnica para revisão: criptografia autenticada de arquivos com
chave de dados aleatória por documento/versão, protegida por chave mestra
separada do banco/pasta de uploads. Persistir ID e versão da chave e metadados
de envelope autenticado, nunca chave mestra em código, log ou arquivo enviado
ao usuário. Falha de autorização, integridade ou chave deve impedir entrega;
separar arquivos temporários, escrever atomicamente, não substituir a única
cópia antes de verificar restauração/reversibilidade.

**Decisão necessária:** serviço ou cofre para chave mestra, titular e
recuperação, rotação, backup e migração dos PDFs legados. Validar perda/
indisponibilidade de chave e rollback com dados fictícios; não habilitar
criptografia automaticamente sobre instalação existente.

## Aprovação de desmascaramento (#108, #133, #136, #95, #80)

A matriz RBAC continua sendo a referência de autorização. A aprovação adicional
opcional está publicada (migration 009), sem substituir RBAC. A solicitação não
expõe original ou parcial automaticamente: solicitação
autenticada de usuário com vínculo ativo à equipe; aprovação/recusa por
responsável atual da mesma equipe, sem autoaprovação, com motivo,
escopo de documento/versão, expiração, revogação e auditoria. Revalidar vínculos,
decisão e validade no acesso. Nunca atravessar organizações.

**Decisão necessária:** se uma aprovação pode conceder acesso excepcional
a alguém que não atinge o nível mínimo do RBAC; qual versão e prazo são
permitidos e quem aprova. Enquanto isso não for definido, não enfraquecer a
autorização vigente nem afirmar que a aprovação excepcional foi implementada.

## IA e demonstração (#86, #234, #278, #281, #284)

O adaptador experimental implementa o contrato de uso seguro para somente
duas amostras versionadas e já foi ensaiado com respostas simuladas.
A integração real depende de chave autorizada, modelo disponível e execução
com fixture inteiramente fictícia, provando tarjas efetivas, limite de quota
e erro seguro. Não encaminhar uploads reais ao provedor por padrão. A conta
gratuita não é base para afirmar adequação a dados pessoais/confidenciais.
A decisão para produção exige revisão dos termos/contrato e dos riscos do
responsável, distinta do aceite da apresentação.

## Escopo de organização e dados legados (#78, #187)

A gestão de vínculos e as consultas de auditoria/conformidade agora filtram
as referências inconsistentes de outra organização. Eventos históricos com
chave estrangeira anulada são preservados; não se pode reconstruir seu escopo
anterior. O CLI de expurgo tem seleção legada por equipe liderada que ainda
exige revisão antes de operação real. Não afirmar isolamento integral de
todos os fluxos. A categorização considera o cargo de cada vínculo, mas os
critérios históricos de aceite e convite/cadastro ainda precisam confirmação.

## Operação (#145, #112, #96, #154, #118, #156, #161, #98, #83, #100, #85)

O RN-006 prevê 30 dias de lixeira. Como a implementação publicada é opt-in,
a janela real e o destino de backup devem ser aprovados antes de ativar
expurgo ou rotinas em servidor real. Agendamento de testes com PostgreSQL e
dados sintéticos não equivale a backup diário de produção. Definir destino
externo protegido, janela de pausa de escritas/fila e responsáveis por alertas,
recuperação, RPO/RTO e incidentes. A implantação do backend e o rollback
operacional permanecem sujeitos a homologação e aprovação.
