"""Expurgo manual da trilha de auditoria (#99).

Apaga os registros de `log_auditoria` mais antigos que o prazo de retencao
(AUDITORIA_RETENCAO_DIAS, padrao 365, minimo 180). A API ja faz isso sozinha
ao subir e uma vez por dia; este comando serve para rodar na hora, por
exemplo num cron do servidor. Executar de dentro de backend/:

    python -m app.tarefas.expurgar_auditoria
"""

from app.core import retencao_auditoria


def main() -> int:
    apagados = retencao_auditoria.rodar_uma_vez()
    print(
        f"{apagados} registro(s) de auditoria apagado(s) "
        f"(retencao de {retencao_auditoria.retencao_dias()} dias)."
    )
    return apagados


if __name__ == "__main__":
    main()
