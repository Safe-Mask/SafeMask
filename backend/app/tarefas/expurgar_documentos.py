"""Expurgo explícito de lixeira. O modo padrão é somente simulação."""
import argparse
import json
import os
import sys
from pathlib import Path

from app.core import armazenamento, retencao_documentos
from app.core.expurgo_documentos import LIMITE_PADRAO, expurgar_vencidos
from app.database import SessionLocal
from app.models.usuario import Usuario

VAR_AGENDADO = "SAFEMASK_EXPURGO_AGENDADO"
VAR_OPERADOR = "SAFEMASK_EXPURGO_OPERADOR_ID"


def _operador_agendado(args):
    """Agendamento jamais herda operador/volume implícito de uma conta."""
    if os.getenv(VAR_AGENDADO, "").strip().lower() != "true":
        raise retencao_documentos.ConfiguracaoInvalida("Agendamento não habilitado.")
    bruto = os.getenv(VAR_OPERADOR, "").strip()
    if not bruto.isascii() or not bruto.isdigit() or not 1 <= int(bruto) <= 2147483647:
        raise retencao_documentos.ConfiguracaoInvalida("Operador agendado inválido.")
    operador_id = int(bruto)
    if args.operador_id is not None and args.operador_id != operador_id:
        raise retencao_documentos.ConfiguracaoInvalida("Operador divergente da configuração.")
    pasta = os.getenv(armazenamento.VARIAVEL_PASTA, "").strip()
    if not pasta or not Path(pasta).is_absolute():
        raise retencao_documentos.ConfiguracaoInvalida("Indique o volume absoluto do agendamento.")
    return operador_id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operador-id", type=int, help="ID de líder responsável pelo expurgo manual.")
    parser.add_argument("--agendado", action="store_true", help="Modo serviço: exige operador e volume explícitos no ambiente; simula por padrão.")
    parser.add_argument("--limite", type=int, default=LIMITE_PADRAO, help="Máximo de registros por execução.")
    parser.add_argument("--executar", action="store_true", help="Aplicar exclusão definitiva, apenas com política habilitada.")
    args = parser.parse_args(argv)
    if not args.agendado and args.operador_id is None:
        parser.error("--operador-id é obrigatório no modo manual.")
    try:
        operador_id = _operador_agendado(args) if args.agendado else args.operador_id
        # Exigir indicação deliberada do volume na execução definitiva,
        # para não usar o storage padrão por engano de uma conta de cron.
        if args.executar and not os.getenv(armazenamento.VARIAVEL_PASTA, "").strip():
            raise retencao_documentos.ConfiguracaoInvalida("Indique a pasta de uploads.")
        with SessionLocal() as db:
            operador = db.get(Usuario, operador_id)
            if operador is None or not retencao_documentos.equipes_lideradas(db, operador):
                print("Operador inválido ou sem equipe liderada.", file=sys.stderr)
                return 2
            raiz = armazenamento.pasta_uploads()
            relatorio = expurgar_vencidos(db, operador, originais=raiz / "originais",
                                          censurados=raiz / "censurados", executar=args.executar,
                                          limite=args.limite)
        print(json.dumps(relatorio, ensure_ascii=False))
        return int(any(relatorio[c] for c in ("falhas", "falhas_arquivos", "ocupados", "invalidos", "ignorados")))
    except (retencao_documentos.ConfiguracaoInvalida, ValueError):
        print("Política, limite ou armazenamento indisponível. Revise a configuração.", file=sys.stderr)
        return 2
    except Exception:
        # O relatório de auditoria contém os resultados persistidos; não
        # imprimir traceback, conexão, caminho ou títulos em erro operacional.
        print("Expurgo interrompido. Revise a auditoria antes de repetir.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
