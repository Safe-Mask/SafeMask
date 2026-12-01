# Retenção da trilha de auditoria

**Situação:** aceita · **Issue:** #99 (também #157 e #159)

## Contexto

A trilha de auditoria (`log_auditoria`) registra quem fez o quê, em qual documento, de qual IP e quando, inclusive as tentativas negadas. Isso é **dado pessoal**: a pessoa é identificada pelo `user_id`, e o IP também identifica.

Duas leis puxam em sentidos opostos:

- **LGPD (Lei 13.709/2018), art. 6º, III (necessidade) e art. 15:** o dado pessoal só pode ser guardado enquanto for necessário; terminado o prazo, deve ser eliminado.
- **Marco Civil da Internet (Lei 12.965/2014), art. 15:** quem oferece uma aplicação na internet deve guardar os registros de acesso por **pelo menos seis meses**.

Antes desta decisão, a trilha crescia para sempre.

## Decisão

- Os registros mais antigos que `AUDITORIA_RETENCAO_DIAS` são **apagados de vez** (expurgo). O padrão é **365 dias**: um ano cobre o ciclo de uma auditoria anual e fica bem acima do mínimo legal.
- O prazo **nunca fica abaixo de 180 dias**. Um valor menor vira 180, e o log avisa. Um valor inválido usa o padrão.
- O expurgo roda **quando a API sobe** e depois **a cada `AUDITORIA_EXPURGO_INTERVALO_HORAS`** (padrão 24), numa thread de fundo com sessão própria do banco. `0` desliga o agendamento. Rodar só na subida não bastaria: com o servidor ligado por meses, nada seria apagado.
- Comando manual: `python -m app.tarefas.expurgar_auditoria`.
- A consulta (`GET /auditoria`) devolve `retencao_dias`, e a tela de histórico mostra o prazo a quem consulta.
- O expurgo **nunca derruba a API**: se o banco falhar, o erro vai para o log e a próxima rodada tenta de novo.

## Consequências

- O que passa do prazo some também da exportação em CSV. Quem precisar guardar mais tempo (por exemplo, por um processo em andamento) deve exportar antes ou aumentar o prazo.
- O próprio expurgo não vira linha na trilha: `log_auditoria.user_id` é obrigatório, e o expurgo não tem um usuário. Ele fica registrado no log da aplicação, com a quantidade apagada e a data de corte.
- No Render gratuito, a API dorme quando fica parada. O expurgo roda de novo ao acordar, porque ele também roda na subida.

## Fora do escopo

- Anonimizar o IP antes do fim do prazo.
- Prazos diferentes por organização ou por tipo de evento.
- Retenção dos documentos e dos logs da aplicação (são outros itens do backlog).
