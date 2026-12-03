import hashlib
import tempfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.core import (
    aprovacao_desmascaramento,
    armazenamento,
    comprovante,
    fila,
    politica_niveis,
    retencao_documentos,
    revisao,
    tenancy,
)
from app.core import (
    integridade_documentos as integridade,
)
from app.core.audit import (
    ACAO_EXCLUIR_DOCUMENTO,
    ACAO_GERAR_COMPROVANTE,
    ACAO_LISTAR_DOCUMENTOS,
    ACAO_RESTAURAR_DOCUMENTO,
    ACAO_REVISAR_TARJAS,
    ACAO_UPLOAD,
    ACAO_UPLOAD_CENSURADO,
    ACAO_VER_CENSURADO,
    ACAO_VER_ORIGINAL,
    ACAO_VER_PARCIAL,
    RESULTADO_NEGADO,
    registrar,
)
from app.core.autorizacao import (
    cargo_na_equipe,
    equipe_do_usuario,
    nivel_min_original,
    nivel_min_parcial,
)
from app.core.current_user import get_current_user
from app.core.datas import iso_utc
from app.core.file_responses import CSP_ARQUIVO, responder_arquivo
from app.core.logs_operacionais import emitir_operacional
from app.core.uploads import ler_e_validar_upload
from app.database import get_db
from app.models.dado_sensivel import DadoSensivel
from app.models.documentos import Documento
from app.models.equipe import Equipe
from app.models.log_auditoria import LogAuditoria
from app.models.usuario import Usuario
from app.models.usuario_equipe import UsuarioEquipe
from scanner.coordenadas import ESPACO_PDF
from scanner.gemini_demo import GeminiDemoIndisponivel
from scanner.scanner import DocumentScanner, NenhumaMascaraAplicavel, OcrIndisponivel

router = APIRouter(prefix="/documentos", tags=["Documentos"])
# Excluir documento e acao de lider (nivel 3): e definitiva e alcanca o
# original. Supervisor e membro recebem 403.
NIVEL_MIN_EXCLUSAO = 3
# Documento na fila ainda vai ser gravado pelo processador do lote.
STATUS_EM_PROCESSAMENTO = ("AGUARDANDO", "PROCESSANDO")

# Criar diretórios de uploads se não existir
# Pasta configuravel por SAFEMASK_PASTA_UPLOADS (app/core/armazenamento.py).
UPLOAD_DIR = armazenamento.pasta_uploads()
ORIGINAIS_DIR, CENSURADOS_DIR = armazenamento.preparar(UPLOAD_DIR)

scanner_instance = None

def get_scanner():
    global scanner_instance
    if scanner_instance is None:
        scanner_instance = DocumentScanner()
    return scanner_instance


@router.post("/upload", status_code=status.HTTP_201_CREATED)
@retencao_documentos.proteger_escrita
async def upload_documento(
    request: Request,
    file: UploadFile = File(...),
    titulo: str = Form(...),
    nivel_seguranca: int = Form(1),
    teams: str = Form(...),  # JSON array de team_ids como string
    ignorar: str = Form("[]"),  # revisao das tarjas: ids desmarcados
    trechos_extras: str = Form("[]"),  # revisao das tarjas: textos a cobrir
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user)
):
    team_ids = normalizar_team_ids(teams)
    ids_ignorados = revisao.ler_ignorados(ignorar)
    trechos = revisao.ler_trechos(trechos_extras)

    if nivel_seguranca < 1 or nivel_seguranca > 4:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nível de segurança inválido (1-4)."
        )

    usuario_equipes = (
        db.query(UsuarioEquipe)
        .join(Equipe, Equipe.team_id == UsuarioEquipe.team_id)
        .filter(
            UsuarioEquipe.user_id == usuario_atual.user_id,
            Equipe.organizacao_id == tenancy.exigir_organizacao(usuario_atual),
            UsuarioEquipe.team_id.in_(team_ids)
        )
        .all()
    )
    if not usuario_equipes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Voce nao faz parte de nenhuma das equipes selecionadas."
        )

    conteudo, caminho_nome = await ler_e_validar_upload(file, Path(file.filename or ""))
    extensao = caminho_nome.suffix.lower() or ".pdf"
    hash_arquivo = hashlib.sha256(conteudo).hexdigest()
    nome_arquivo = f"{hash_arquivo}{extensao}"
    caminho_original = ORIGINAIS_DIR / nome_arquivo

    try:
        integridade.gravar_original(caminho_original, conteudo, hash_arquivo)
    except integridade.IntegridadeInvalida:
        emitir_operacional("integridade_ingestao", "negado")
        raise HTTPException(409, "Arquivo original indisponível ou com integridade inválida.") from None

    niveis_principal = politica_niveis.niveis_da_equipe(db, usuario_equipes[0].team_id)
    novos = []
    try:
        # Processa os bytes validados da requisição, nunca reabre a origem
        # compartilhada. A saída privada não sobrescreve revisão anterior.
        with tempfile.TemporaryDirectory(prefix=".scan-", dir=CENSURADOS_DIR) as pasta:
            staging = Path(pasta)
            entrada = staging / "entrada.pdf"
            entrada.write_bytes(conteudo)
            saida_staging = staging / "saida"
            saida_staging.mkdir()
            # O scanner roda UMA vez e gera o PDF tarjado a partir do primeiro vínculo.
            resultado = get_scanner().scan_and_save(
                file_path=str(entrada),
                db=db,
                user_team_id=usuario_equipes[0].user_team_id,
                nome_original=titulo,
                nivel_seguranca=nivel_seguranca,
                dir_original=ORIGINAIS_DIR,
                dir_censurado=saida_staging,
                # Nivel exigido de cada tipo de dado: politica da equipe de destino.
                niveis=niveis_principal,
                ignorar=ids_ignorados,
                trechos_extras=trechos,
            )

            principal = db.get(Documento, resultado["doc_id"])
            if principal is None or principal.hash_documento != hash_arquivo or resultado["hash"] != hash_arquivo or principal.status_processamento != "CONCLUIDO":
                raise integridade.IntegridadeInvalida("saida_invalida")
            saida_scanner = Path(principal.caminho_storage)
            novos.append(integridade.instalar_tarjado(principal, saida_scanner, saida_staging, CENSURADOS_DIR))
            # Compartilha os mesmos bytes censurados, com nome exclusivo para
            # cada registro (inclusive para restauração e auditoria da equipe).
            chave_cripto = gerar_chave_criptografica(hash_arquivo, usuario_atual.user_id)
            docs_compartilhados = []
            for usuario_equipe in usuario_equipes[1:]:
                doc_compartilhado = Documento(
                    user_team_id=usuario_equipe.user_team_id,
                    nome_original=titulo,
                    extensao=extensao.lstrip(".").lower(),
                    tamanho_bytes=len(conteudo),
                    nivel_seguranca=nivel_seguranca,
                    chave_criptografica=chave_cripto,
                    hash_documento=hash_arquivo,
                    caminho_storage="",
                    status_processamento="CONCLUIDO"
                )
                db.add(doc_compartilhado)
                docs_compartilhados.append(doc_compartilhado)

            # Sem o flush, as copias ainda nao tem doc_id para receber os itens.
            db.flush()

            for copia in docs_compartilhados:
                novos.append(integridade.instalar_tarjado(
                    copia, saida_scanner, saida_staging, CENSURADOS_DIR, esperado=principal.hash_censurado))
            # Os itens sensiveis sao vinculados ao doc_id de quem fez o upload.
            # Sem esta copia, /parcial de uma equipe secundaria nao acha nada a
            # cobrir e devolve o PDF original sem censura.
            duplicar_itens_sensiveis(db, resultado["doc_id"], docs_compartilhados)
            # Cada copia segue a politica da propria equipe; tipo que a politica
            # nao conhece (ex.: do NER) mantem o nivel detectado.
            for doc_copia, vinculo in zip(docs_compartilhados, usuario_equipes[1:], strict=True):
                aplicar_politica_da_equipe(db, doc_copia, vinculo.team_id, niveis_principal)

            # O scanner tira a extensao do `nome_original`, que aqui e o titulo
            # digitado e nao tem extensao: o principal ficava com ela vazia.
            db.query(Documento).filter(Documento.doc_id == resultado["doc_id"]).update(
                {Documento.extensao: extensao.lstrip(".").lower()}, synchronize_session=False
            )

        db.commit()
        # Um evento por documento criado: cada equipe de destino encontra o
        # seu no proprio historico.
        # Ajustes da revisao: um evento por documento, so com contagens.
        houve_revisao = bool(resultado.get("ignorados") or trechos)
        detalhe = revisao.detalhe_da_revisao(
            resultado.get("ignorados", 0), len(trechos), resultado.get("trechos_nao_encontrados", 0),
        )
        for doc_criado in [db.get(Documento, resultado["doc_id"]), *docs_compartilhados]:
            if doc_criado is not None:
                registrar(db, request, usuario_atual.user_id, ACAO_UPLOAD, documento=doc_criado)
                if houve_revisao:
                    registrar(
                        db, request, usuario_atual.user_id, ACAO_REVISAR_TARJAS,
                        documento=doc_criado, detalhe=detalhe,
                    )

        return {
            "mensagem": "Documento processado e censurado com sucesso.",
            "doc_id": resultado["doc_id"],
            "hash": resultado["hash"],
            "total_sensiveis": resultado["total_sensiveis"],
            "cpf_censurados": resultado["cpf_censurados"],
            "status": resultado["status"],
            "desmarcados": resultado.get("ignorados", 0),
            "trechos_nao_encontrados": resultado.get("trechos_nao_encontrados", 0),
        }

    except GeminiDemoIndisponivel:
        db.rollback()
        _remover_saidas_nao_referenciadas(db, novos)
        emitir_operacional("processar_documento", "erro")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Demonstração Gemini indisponível. Confira a configuração e a cota com o responsável.",
        ) from None

    except OcrIndisponivel as e:
        # Falta de instalacao no servidor, nao defeito do arquivo: o usuario
        # recebe o motivo em vez do "Erro ao processar documento" generico.
        db.rollback()
        _remover_saidas_nao_referenciadas(db, novos)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)) from e

    except Exception as e:
        db.rollback()
        _remover_saidas_nao_referenciadas(db, novos)
        emitir_operacional("processar_documento", "erro")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erro ao processar documento."
        ) from e



@router.post("/analisar")
async def analisar_documento(
    file: UploadFile = File(...),
    usuario_atual: Usuario = Depends(get_current_user),
):
    """Mostra o que o upload vai tarjar, sem gravar nada (revisao das tarjas).

    Mesmas recusas do upload. Cada achado sai MASCARADO, com o id que o envio
    usa para desmarca-lo. O PDF fica numa pasta temporaria so durante a
    analise: nada vai para o banco, para a pasta dos arquivos ou para a
    auditoria. O evento e o do upload, quando o documento e salvo.
    """
    conteudo, _ = await ler_e_validar_upload(file, Path(file.filename or ""))
    with tempfile.TemporaryDirectory(prefix="safemask-analise-") as pasta:
        caminho = Path(pasta) / "analise.pdf"
        caminho.write_bytes(conteudo)
        try:
            achados = get_scanner().detectar_achados(str(caminho))
        except GeminiDemoIndisponivel:
            emitir_operacional("analisar_documento", "erro")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Demonstração Gemini indisponível. Confira a configuração e a cota com o responsável.",
            ) from None
        except OcrIndisponivel as e:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)) from e
        except Exception as e:
            emitir_operacional("analisar_documento", "erro")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Erro ao analisar o documento.",
            ) from e
    return {
        "achados": [
            {
                "id": a["id"],
                "tipo": a["tipo"],
                "rotulo": politica_niveis.ROTULOS.get(a["tipo"], a["tipo"]),
                "pagina": a["pagina"],
                "valor_mascarado": revisao.mascarar(a["valor"], a["tipo"], sobreposto=a.get("sobreposto", False)),
                "ocorrencias": a["ocorrencias"],
                **({"obrigatorio": True} if a.get("obrigatorio") else {}),
            }
            for a in achados
        ],
        "limites": {
            "trechos": revisao.MAX_TRECHOS,
            "tamanho_min": revisao.TAMANHO_MIN_TRECHO,
            "tamanho_max": revisao.TAMANHO_MAX_TRECHO,
        },
    }

def nome_para_download(nome: str, extensao: str | None) -> str:
    """Nome do arquivo entregue: `<titulo>.<extensao>`.

    A extensao e gravada sem ponto; o titulo digitado normalmente nao tem
    extensao, mas o nome tirado do arquivo pode ja terminar com ela.
    """
    extensao = (extensao or "").lstrip(".")
    if not extensao or nome.lower().endswith(f".{extensao.lower()}"):
        return nome
    return f"{nome}.{extensao}"


def normalizar_team_ids(teams: str) -> list[int]:
    import json

    try:
        parsed_teams = json.loads(teams)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Teams deve ser um array JSON válido.",
        ) from exc

    if not isinstance(parsed_teams, list) or not parsed_teams:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Teams deve conter ao menos um id de equipe.",
        )

    team_ids: list[int] = []
    for team in parsed_teams:
        try:
            team_ids.append(int(team))
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Teams deve ser um array JSON de ids válidos.",
            ) from exc

    # `teams=[1, 1]` criava dois Documentos apontando para o mesmo
    # user_team_id e o mesmo arquivo. O upload nao sofria disso porque sua query
    # usa `.in_()`; `/salvar-censurado` itera a lista e sofria.
    return sorted(set(team_ids))

def gerar_hash_arquivo(conteudo: bytes) -> str:
    """Gera hash SHA256 do arquivo."""
    return hashlib.sha256(conteudo).hexdigest()

def gerar_chave_criptografica(arquivo_hash: str, user_id: int) -> str:
    """Gera uma chave criptográfica baseada no hash e user_id."""
    chave_base = f"{arquivo_hash}:{user_id}:{datetime.utcnow().isoformat()}"
    return hashlib.sha256(chave_base.encode()).hexdigest()


def _exigir_concluido(documento: Documento) -> None:
    if documento.status_processamento != "CONCLUIDO":
        raise HTTPException(409, "O processamento do documento ainda não foi concluído.")


def _recusar_integridade(db, request, usuario, documento, acao, erro):
    registrar(db, request, usuario.user_id, acao, documento=documento,
              resultado=RESULTADO_NEGADO, detalhe=f"integridade_{erro.motivo}")
    codigo = 404 if erro.motivo == "arquivo_ausente" else 409
    raise HTTPException(codigo, "Arquivo indisponível ou com integridade não confirmada.") from None


def _resposta_integridade(snapshot, nome, *, verificado=True, inline=False):
    resposta = responder_arquivo(snapshot.caminho, nome, inline=inline, snapshot=snapshot)
    resposta.headers["X-SafeMask-Integridade"] = "verificado" if verificado else "legado-nao-verificado"
    resposta.headers["Cache-Control"] = "private, no-store"
    return resposta


def _snapshot_censurado(documento, db):
    _exigir_concluido(documento)
    esperado = integridade.referencia_censurada(documento)
    if esperado is None and integridade.estrita():
        raise integridade.IntegridadeInvalida("legado_sem_referencia")
    if esperado is not None and not integridade.sha_valido(esperado):
        raise integridade.IntegridadeInvalida("referencia_invalida")
    try:
        caminho = caminho_armazenado(documento, db)
    except HTTPException:
        raise integridade.IntegridadeInvalida("arquivo_ausente") from None
    return integridade.Snapshot(caminho, esperado)


def _entregar_censurado(db, request, usuario, documento, acao, detalhe, nome, *, inline=False):
    try:
        snapshot = _snapshot_censurado(documento, db)
    except integridade.IntegridadeInvalida as erro:
        _recusar_integridade(db, request, usuario, documento, acao, erro)
    verificado = integridade.referencia_censurada(documento) is not None
    try:
        registrar(db, request, usuario.user_id, acao, documento=documento,
                  detalhe=detalhe if verificado else "integridade_legado_nao_verificado")
        return _resposta_integridade(snapshot, nome, verificado=verificado, inline=inline)
    except Exception:
        snapshot.fechar()
        raise


def _entregar_original(db, request, usuario, documento):
    _exigir_concluido(documento)
    try:
        snapshot = integridade.snapshot_original(documento, ORIGINAIS_DIR)
    except integridade.IntegridadeInvalida as erro:
        _recusar_integridade(db, request, usuario, documento, ACAO_VER_ORIGINAL, erro)
    try:
        registrar(db, request, usuario.user_id, ACAO_VER_ORIGINAL,
                  documento=documento, detalhe="original_integral")
        return _resposta_integridade(snapshot, f"{documento.nome_original}_original.pdf")
    except Exception:
        snapshot.fechar()
        raise


def _remover_saidas_nao_referenciadas(db, novos):
    # Só limpar nomes exclusivos da tentativa. Se o commit ficou ambíguo
    # ou o banco estiver indisponível, preservar bytes em vez de arriscar
    # remover saída que já pertence a registro confirmado.
    try:
        for caminho in novos:
            if not db.query(Documento.doc_id).filter_by(caminho_storage=str(caminho)).first():
                caminho.unlink(missing_ok=True)
    except Exception:
        db.rollback()
        emitir_operacional("limpar_saida_nao_referenciada", "erro")


def caminho_armazenado(documento: Documento, db: Session | None = None) -> Path:
    """Apenas referência explícita dentro do volume configurado."""
    _exigir_concluido(documento)
    if documento.caminho_storage:
        nome = armazenamento.nome_do_arquivo(documento.caminho_storage)
        pela_pasta = CENSURADOS_DIR / nome
        # Caminhos legados Windows/absolutos continuam localizados pelo nome,
        # mas nunca abrir um caminho externo nem escolher versão por hash.
        if nome and pela_pasta.is_file() and not pela_pasta.is_symlink():
            return pela_pasta
    raise HTTPException(404, "Arquivo censurado nao encontrado no armazenamento.")


def duplicar_itens_sensiveis(db: Session, doc_id_origem: int, documentos_destino: list[Documento]) -> int:
    """Replica os DadoSensivel de um documento para outros Documento copias.

    Documento e uma linha por (arquivo, equipe). DadoSensivel aponta para
    doc_id, entao cada copia precisa dos proprios itens para que a descensura
    por cargo funcione igual em todas as equipes.
    """
    itens = db.query(DadoSensivel).filter(DadoSensivel.doc_id == doc_id_origem).all()
    if not itens:
        return 0

    copiados = 0
    for doc_destino in documentos_destino:
        for item in itens:
            db.add(
                DadoSensivel(
                    doc_id=doc_destino.doc_id,
                    tipo_entidade=item.tipo_entidade,
                    conteudo_hash=item.conteudo_hash,
                    pagina=item.pagina,
                    coordenadas=item.coordenadas,
                    espaco_coordenadas=item.espaco_coordenadas,
                    nivel_requerido=item.nivel_requerido,
                )
            )
            copiados += 1
    db.flush()
    return copiados


def aplicar_politica_da_equipe(
    db: Session, documento: Documento, team_id: int, niveis_origem: dict[str, int]
) -> None:
    """Ajusta os itens de uma copia a politica da equipe dela.

    So muda o tipo em que a politica desta equipe difere da equipe de origem
    (a do scan); o resto fica como o scan gravou.
    """
    niveis = politica_niveis.niveis_da_equipe(db, team_id)
    diferentes = {tipo: nivel for tipo, nivel in niveis.items() if niveis_origem.get(tipo) != nivel}
    if not diferentes:
        return
    for item in db.query(DadoSensivel).filter(DadoSensivel.doc_id == documento.doc_id).all():
        if item.tipo_entidade in diferentes:
            item.nivel_requerido = diferentes[item.tipo_entidade]
    db.flush()


def equipe_do_documento(db: Session, documento: Documento) -> Equipe | None:
    """Equipe dona do documento, sem atravessar o tenant.

    `Documento.user_team_id` aponta para o vinculo de equipe, nao para a
    equipe; e o primeiro membro desse vinculo que revelava o `team_id`. Um
    vinculo apontando para equipe de outra organizacao nao resolve.
    """
    return (
        db.query(Equipe)
        .join(UsuarioEquipe, UsuarioEquipe.team_id == Equipe.team_id)
        .join(Usuario, Usuario.user_id == UsuarioEquipe.user_id)
        .filter(UsuarioEquipe.user_team_id == documento.user_team_id,
                Usuario.organizacao_id == Equipe.organizacao_id)
        .distinct()
        .first()
    )


def buscar_documento_autorizado(db: Session, usuario: Usuario, doc_id: int) -> Documento | None:
    """Documento, ou None se o usuario nao puder nem ve-lo.

    Membro de outra equipe/organizacao recebe `None` (a rota transforma em
    404), nunca 403: responder "proibido" confirmaria que o documento existe.
    """
    documento = db.query(Documento).filter(
        Documento.doc_id == doc_id,
        # `ativo` era o soft-delete previsto e nenhuma rota o lia: um documento
        # arquivado continuaria sendo servido e listado.
        Documento.ativo.is_(True),
    ).first()
    if not documento:
        return None

    equipe = equipe_do_documento(db, documento)
    if not equipe:
        return None

    organizacao_id = tenancy.exigir_organizacao(usuario)
    if equipe.organizacao_id != organizacao_id:
        return None

    return documento if cargo_na_equipe(db, usuario, equipe.team_id) else None


def registrar_acesso_negado(db: Session, request, usuario: Usuario, doc_id: int, acao: str) -> None:
    """Registra a tentativa de quem e da organizacao mas nao da equipe do documento.

    Documento inexistente ou de outra organizacao nao gera evento: o
    historico da organizacao dona nao deve receber nomes de outra empresa, e
    para quem tentou a resposta continua 404.
    """
    documento = db.query(Documento).filter(Documento.doc_id == doc_id).first()
    if not documento:
        return
    equipe = equipe_do_documento(db, documento)
    if not equipe or equipe.organizacao_id != usuario.organizacao_id:
        return
    registrar(
        db, request, usuario.user_id, acao,
        documento=documento, team_id=equipe.team_id, resultado=RESULTADO_NEGADO,
    )

@router.get("/censurados")
def listar_documentos_censurados(
    request: Request,
    team_id: int | None = Query(default=None, ge=1),
    busca: str | None = Query(default=None, max_length=255),
    nivel_seguranca: int | None = Query(default=None, ge=1, le=4),
    status_processamento: Literal["AGUARDANDO", "PROCESSANDO", "CONCLUIDO", "ERRO"] | None = None,
    data_inicio: date | None = None,
    data_fim: date | None = None,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user)
):
    if data_inicio and data_fim and data_inicio > data_fim:
        raise HTTPException(status_code=422, detail="Período inválido.")
    organizacao_id = tenancy.exigir_organizacao(usuario_atual)
    team_ids = [
        row.team_id
        for row in (
            db.query(UsuarioEquipe.team_id)
            .filter(UsuarioEquipe.user_id == usuario_atual.user_id)
            .distinct()
            .all()
        )
    ]

    if not team_ids:
        return {
            "usuario": {
                "user_id": usuario_atual.user_id,
                "nome": usuario_atual.nome,
                "email": usuario_atual.email,
            },
            "total": 0,
            "documentos": [],
        }

    consulta = (
        db.query(
            Documento.doc_id,
            Documento.nome_original,
            Documento.extensao,
            Documento.nivel_seguranca,
            Documento.criado_em,
            Documento.tamanho_bytes,
            Documento.status_processamento,
            Equipe.team_id,
            Equipe.nome.label("equipe_nome"),
            UsuarioEquipe.user_team_id,
        )
        .join(UsuarioEquipe, UsuarioEquipe.user_team_id == Documento.user_team_id)
        .join(Equipe, Equipe.team_id == UsuarioEquipe.team_id)
        .join(Usuario, Usuario.user_id == UsuarioEquipe.user_id)
        .filter(
            UsuarioEquipe.team_id.in_(team_ids),
            Usuario.organizacao_id == Equipe.organizacao_id,
            Equipe.organizacao_id == organizacao_id,
            Documento.ativo.is_(True),
        )
    )
    if team_id is not None:
        consulta = consulta.filter(Equipe.team_id == team_id)
    if busca:
        consulta = consulta.filter(Documento.nome_original.icontains(busca, autoescape=True))
    if nivel_seguranca is not None:
        consulta = consulta.filter(Documento.nivel_seguranca == nivel_seguranca)
    if status_processamento is not None:
        consulta = consulta.filter(Documento.status_processamento == status_processamento)
    if data_inicio:
        consulta = consulta.filter(Documento.criado_em >= datetime.combine(data_inicio, time.min))
    if data_fim:
        consulta = consulta.filter(Documento.criado_em <= datetime.combine(data_fim, time.max))
    documentos = consulta.order_by(Documento.criado_em.desc(), Documento.doc_id.desc()).all()

    return {
        "usuario": {
            "user_id": usuario_atual.user_id,
            "nome": usuario_atual.nome,
            "email": usuario_atual.email,
        },
        "total": len(documentos),
        "documentos": [
            {
                "doc_id": row.doc_id,
                "nome_original": row.nome_original,
                "extensao": row.extensao,
                "nivel_seguranca": row.nivel_seguranca,
                "tamanho_bytes": row.tamanho_bytes,
                "status_processamento": row.status_processamento,
                "criado_em": iso_utc(row.criado_em),
                "team_id": row.team_id,
                "equipe_nome": row.equipe_nome,
                "user_team_id": row.user_team_id,
            }
            for row in documentos
        ],
    }


@router.get("/censurados/{doc_id}")
def obter_documento_censurado(
    request: Request,
    doc_id: int,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user)
):
    documento = buscar_documento_autorizado(db, usuario_atual, doc_id)

    if not documento:
        registrar_acesso_negado(db, request, usuario_atual, doc_id, ACAO_VER_CENSURADO)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Documento não encontrado ou sem acesso.",
        )

    equipe = equipe_do_documento(db, documento)
    autor = None
    if equipe:
        autor = (
            db.query(Usuario)
            .join(UsuarioEquipe, UsuarioEquipe.user_id == Usuario.user_id)
            .filter(UsuarioEquipe.user_team_id == documento.user_team_id,
                    Usuario.organizacao_id == equipe.organizacao_id)
            .first()
        )

    cargo = cargo_na_equipe(db, usuario_atual, equipe.team_id) if equipe else None

    registrar(db, request, usuario_atual.user_id, ACAO_VER_CENSURADO, documento=documento)

    return {
        "doc_id": documento.doc_id,
        "nome_original": documento.nome_original,
        "extensao": documento.extensao,
        "tamanho_bytes": documento.tamanho_bytes,
        "nivel_seguranca": documento.nivel_seguranca,
        # `hash_documento` e `caminho_storage` ficam no servidor. O hash e a
        # identificador de conteúdo que localiza os originais, e o
        # caminho entrega o layout do disco: quem tem documento teu nao tem por
        # que saber onde ele mora. `chave_criptografica` tambem fica de fora:
        # e um SHA-256 de metadados e nenhum caminho do codigo cifra com ela;
        # a tela mostrava o valor como se fosse uma chave (PI-III #146).
        "criado_em": iso_utc(documento.criado_em),
        "status_processamento": documento.status_processamento,
        # Ter referência registrada não significa que o arquivo atual já foi
        # verificado: a conferência é feita sobre o snapshot da entrega.
        "integridade_censurado": (
            "referencia_registrada" if integridade.sha_valido(integridade.referencia_censurada(documento))
            else "legado_nao_verificado" if integridade.referencia_censurada(documento) is None
            else "referencia_invalida"
        ),
        "autor_nome": autor.nome if autor else None,
        "equipe": {
            "team_id": equipe.team_id if equipe else None,
            "nome": equipe.nome if equipe else None,
        },
        # Mesmo campo da listagem: a tela preenche "Equipe" com ele (PI-III #187).
        "equipe_nome": equipe.nome if equipe else None,
        "cargo_usuario": cargo,
        # O nivel de seguranca do documento entra no calculo (PI-III #176).
        "pode_descensurar": bool(cargo and cargo["nivel"] >= nivel_min_original(documento.nivel_seguranca)),
        "pode_descensura_parcial": bool(cargo and cargo["nivel"] >= nivel_min_parcial(documento.nivel_seguranca)),
        "acesso_minimo": {
            "parcial": nivel_min_parcial(documento.nivel_seguranca),
            "original": nivel_min_original(documento.nivel_seguranca),
        },
        # Exclusao: so o lider da equipe dona; a tela mostra o botao por isto.
        "pode_excluir": bool(cargo and cargo["nivel"] >= NIVEL_MIN_EXCLUSAO),
        "modo_exclusao": _modo_exclusao(),
        "preview_url": f"/documentos/censurados/{documento.doc_id}/arquivo",
    }


@router.get("/censurados/{doc_id}/arquivo")
@retencao_documentos.proteger_escrita
def obter_arquivo_documento_censurado(
    request: Request,
    doc_id: int,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user)
):
    documento = buscar_documento_autorizado(db, usuario_atual, doc_id)

    if not documento:
        registrar_acesso_negado(db, request, usuario_atual, doc_id, ACAO_VER_CENSURADO)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Arquivo não encontrado ou sem acesso.",
        )

    return _entregar_censurado(
        db, request, usuario_atual, documento, ACAO_VER_CENSURADO, "censurado_tarjado",
        nome_para_download(documento.nome_original, documento.extensao), inline=True,
    )


@router.get("/{doc_id}/original")
@retencao_documentos.proteger_escrita
def obter_documento_original(
    request: Request,
    doc_id: int,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user)
):
    """
    Retorna o PDF original (sem censura) para usuarios com cargo de nivel
    suficiente (ex.: lider). Membros recebem 403.
    """
    documento = buscar_documento_autorizado(db, usuario_atual, doc_id)

    if not documento:
        registrar_acesso_negado(db, request, usuario_atual, doc_id, ACAO_VER_ORIGINAL)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Documento não encontrado ou sem acesso.",
        )

    equipe = equipe_do_documento(db, documento)
    cargo = cargo_na_equipe(db, usuario_atual, equipe.team_id) if equipe else None
    if not cargo or cargo["nivel"] < nivel_min_original(documento.nivel_seguranca):
        registrar(
            db, request, usuario_atual.user_id, ACAO_VER_ORIGINAL,
            documento=documento, resultado=RESULTADO_NEGADO,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Seu cargo nao permite acessar a versao original deste documento.",
        )

    with aprovacao_desmascaramento.exigir(db, request, usuario_atual, documento, "original", cargo["nivel"]):
        return _entregar_original(db, request, usuario_atual, documento)


@router.get("/{doc_id}/comprovante")
def obter_comprovante(
    request: Request,
    doc_id: int,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user),
):
    """Comprovante de anonimizacao em PDF, gerado em memoria (PI-III #217).

    Mesma regra de acesso da versao com tarja: qualquer membro da equipe
    dona; quem esta fora recebe 404, e a tentativa de quem e da organizacao
    fica na trilha. Nenhum dado pessoal do documento entra: so tipos,
    quantidades, paginas e metadados.
    """
    documento = buscar_documento_autorizado(db, usuario_atual, doc_id)
    if not documento:
        registrar_acesso_negado(db, request, usuario_atual, doc_id, ACAO_GERAR_COMPROVANTE)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Documento não encontrado ou sem acesso.",
        )

    equipe = equipe_do_documento(db, documento)
    vinculo = db.query(UsuarioEquipe).filter(UsuarioEquipe.user_team_id == documento.user_team_id).first()
    autor = db.get(Usuario, vinculo.user_id) if vinculo else None

    # So tipo, pagina e quantidade: o conteudo_hash nem e lido.
    por_tipo: dict[str, dict] = {}
    for tipo, pagina in (
        db.query(DadoSensivel.tipo_entidade, DadoSensivel.pagina)
        .filter(DadoSensivel.doc_id == documento.doc_id)
        .order_by(DadoSensivel.sensivel_id)
    ):
        item = por_tipo.setdefault(tipo, {"quantidade": 0, "paginas": set()})
        item["quantidade"] += 1
        item["paginas"].add(pagina or 0)
    contagens = [(tipo, v["quantidade"], sorted(v["paginas"])) for tipo, v in por_tipo.items()]

    revisao_evento = (
        db.query(LogAuditoria.detalhe)
        .filter(LogAuditoria.doc_id == documento.doc_id, LogAuditoria.acao == ACAO_REVISAR_TARJAS)
        .order_by(LogAuditoria.log_id)
        .first()
    )

    pdf = comprovante.montar(
        documento,
        equipe_nome=equipe.nome if equipe else None,
        autor_nome=autor.nome if autor else None,
        contagens=contagens,
        ajustes=revisao_evento[0] if revisao_evento else None,
        gerado_por=usuario_atual.nome,
        rotulos=politica_niveis.ROTULOS,
    )
    registrar(db, request, usuario_atual.user_id, ACAO_GERAR_COMPROVANTE, documento=documento)
    nome = quote(f"{documento.nome_original}_comprovante.pdf")
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename*=utf-8''{nome}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": CSP_ARQUIVO,
        },
    )

def chave_dos_itens(itens_para_cobrir: dict) -> str:
    """Assinatura do conjunto de caixas a cobrir.

    Assinatura usada no antigo cache de versao, mantida para identificar
    artefatos legados. A rota nao confia mais na existencia desse arquivo.
    """
    import json

    normalizado = sorted(
        (pagina, espaco, list(coordenadas if coordenadas is not None else []))
        for pagina, caixas in itens_para_cobrir.items()
        for coordenadas, espaco in caixas
    )
    return hashlib.sha256(
        json.dumps(normalizado, sort_keys=True).encode()
    ).hexdigest()[:12]


@router.get("/{doc_id}/parcial")
@retencao_documentos.proteger_escrita
def obter_documento_parcial(
    request: Request,
    doc_id: int,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user)
):
    """Descensura parcial por cargo.

    Revela os dados sensiveis cujo nivel_requerido <= cargo.nivel do usuario;
    os itens de nivel acima continuam cobertos. O lider (nivel >=
    nivel_min_descensura()) recebe o documento original integral.
    """
    documento = buscar_documento_autorizado(db, usuario_atual, doc_id)
    if not documento:
        registrar_acesso_negado(db, request, usuario_atual, doc_id, ACAO_VER_PARCIAL)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Documento não encontrado ou sem acesso.",
        )

    equipe = equipe_do_documento(db, documento)
    cargo = cargo_na_equipe(db, usuario_atual, equipe.team_id) if equipe else None
    if not cargo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Voce nao faz parte da equipe deste documento.",
        )

    # Nivel de seguranca do documento: abaixo do minimo da parcial, nem a
    # parcial e entregue; so a versao com tarja.
    if cargo["nivel"] < nivel_min_parcial(documento.nivel_seguranca):
        registrar(
            db, request, usuario_atual.user_id, ACAO_VER_PARCIAL,
            documento=documento, resultado=RESULTADO_NEGADO,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="O nivel de seguranca deste documento nao permite a descensura para o seu cargo.",
        )

    _exigir_concluido(documento)

    versao = "original" if cargo["nivel"] >= nivel_min_original(documento.nivel_seguranca) else "parcial"
    with aprovacao_desmascaramento.exigir(db, request, usuario_atual, documento, versao, cargo["nivel"]):
        if versao == "original":
            return _entregar_original(db, request, usuario_atual, documento)
        return _entregar_parcial(db, request, usuario_atual, documento, cargo["nivel"])


def _entregar_parcial(db, request, usuario_atual, documento, nivel):
    # Itens que devem permanecer cobertos para este nivel de acesso.
    itens = (
        db.query(DadoSensivel)
        .filter(
            DadoSensivel.doc_id == documento.doc_id,
            DadoSensivel.nivel_requerido > nivel,
        )
        .all()
    )

    # (coordenadas, espaco): o espaco ve de DadoSensivel. Sem ele, as caixas de
    # uma pagina escaneada (pixels) seriam reprojetadas como pontos do PDF e a
    # tarja sairia deslocada — o dado ficaria visivel na descensura parcial.
    itens_para_cobrir: dict = {}
    for item in itens:
        itens_para_cobrir.setdefault(item.pagina, []).append(
            (item.coordenadas, item.espaco_coordenadas or ESPACO_PDF, item.tipo_entidade)
        )

    # Nenhum item acima do cargo: a versão censurada ainda é obrigatória.
    if not itens_para_cobrir:
        return _entregar_censurado(
            db, request, usuario_atual, documento, ACAO_VER_PARCIAL, f"parcial_nivel{nivel}",
            f"{documento.nome_original}_censurado.pdf",
        )

    # A derivação usa apenas bytes cuja origem foi verificada. Nenhuma
    # parcial persistida ou cache legado é reutilizado.
    try:
        referencia = integridade.referencia_censurada(documento)
        if integridade.estrita() and referencia is None:
            raise integridade.IntegridadeInvalida("legado_sem_referencia")
        if referencia is not None and not integridade.sha_valido(referencia):
            raise integridade.IntegridadeInvalida("referencia_invalida")
        origem = integridade.snapshot_original(documento, ORIGINAIS_DIR)
    except integridade.IntegridadeInvalida as erro:
        _recusar_integridade(db, request, usuario_atual, documento, ACAO_VER_PARCIAL, erro)
    try:
        with origem, tempfile.TemporaryDirectory(prefix="parcial-") as pasta:
            caminho_parcial = get_scanner().gerar_pdf_parcial(
                file_path=str(origem.caminho),
                itens_para_cobrir=itens_para_cobrir,
                dir_destino=Path(pasta),
                nome_saida="parcial.pdf",
            )
            if Path(caminho_parcial).parent.resolve() != Path(pasta).resolve():
                raise integridade.IntegridadeInvalida("saida_invalida")
            snapshot = integridade.Snapshot(Path(caminho_parcial))
        verificado = integridade.referencia_censurada(documento) is not None
        try:
            registrar(
                db, request, usuario_atual.user_id, ACAO_VER_PARCIAL,
                documento=documento, detalhe=f"parcial_nivel{nivel}" if verificado else "integridade_legado_nao_verificado",
            )
            return _resposta_integridade(snapshot, f"{documento.nome_original}_parcial_nivel{nivel}.pdf",
                                         verificado=verificado)
        except Exception:
            snapshot.fechar()
            raise
    except integridade.IntegridadeInvalida as erro:
        _recusar_integridade(db, request, usuario_atual, documento, ACAO_VER_PARCIAL, erro)
    except NenhumaMascaraAplicavel as exc:
        emitir_operacional("descensura_sem_mascaras", "negado", doc_id=documento.doc_id)
        # O arquivo integral legado permanece acessivel em sua rota propria;
        # nao o usar como substituto sem comprovar cobertura desta derivacao.
        registrar(
            db, request, usuario_atual.user_id, ACAO_VER_PARCIAL,
            documento=documento, detalhe="parcial_mapeamento_incompleto",
            resultado=RESULTADO_NEGADO,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Nao foi possivel validar todas as tarjas da versao parcial.",
        ) from exc
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao gerar a descensura parcial.",
        ) from e



# Upload em lote: cada arquivo fica como Documento AGUARDANDO; a fila
# (core.fila) processa em background. Mais que isto por lotes satura a
# resposta e o OCR de maquinas pequenas.
MAX_ARQUIVOS_POR_LOTE = 50
STATUS_AGUARDANDO = "AGUARDANDO"
STATUS_RECUSADO = "RECUSADO"


@router.post("/upload/lote", status_code=status.HTTP_202_ACCEPTED)
@retencao_documentos.proteger_escrita
async def upload_documentos_lote(
    request: Request,
    files: list[UploadFile] = File(...),
    team_id: int = Form(...),
    nivel_seguranca: int = Form(1),
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user)
):
    """Ingestao em volume: varios PDFs numa so requisicao.

    Valida cada arquivo cedo (formato/magic bytes); os validos ganham um
    Documento AGUARDANDO e entram na fila de scan; os invalidos sao recusados
    nominalmente, sem travar o lote inteiro. O corpo responde antes do
    processamento: o status vira PROCESSANDO/CONCLUIDO pela fila, visivel nos
    metadados e listagens do documento.

    Lote vai para uma equipe so: pertence a um dono unico (o compartilhamento
    por multi-equipes do upload individual segue existindo la).
    """
    if nivel_seguranca < 1 or nivel_seguranca > 4:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nível de segurança inválido (1-4)."
        )

    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Envie ao menos um arquivo.",
        )
    if len(files) > MAX_ARQUIVOS_POR_LOTE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Limite de {MAX_ARQUIVOS_POR_LOTE} arquivos por lote.",
        )

    vinculo = equipe_do_usuario(db, usuario_atual, team_id)
    if not vinculo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Voce nao faz parte dessa equipe.",
        )

    itens: list[dict] = []
    criados: list[Documento] = []

    for arquivo in files:
        nome_seguro = Path(arquivo.filename or "").name
        try:
            conteudo, caminho_nome = await ler_e_validar_upload(arquivo, Path(nome_seguro))
        except HTTPException as erro:
            itens.append({
                "nome": nome_seguro,
                "doc_id": None,
                "status": STATUS_RECUSADO,
                "motivo": erro.detail,
            })
            continue

        extensao = caminho_nome.suffix.lower() or ".pdf"
        hash_arquivo = gerar_hash_arquivo(conteudo)
        nome_arquivo = f"{hash_arquivo}{extensao}"
        caminho_original = ORIGINAIS_DIR / nome_arquivo
        try:
            integridade.gravar_original(caminho_original, conteudo, hash_arquivo)
        except integridade.IntegridadeInvalida:
            emitir_operacional("integridade_ingestao_lote", "negado")
            itens.append({"nome": nome_seguro, "doc_id": None, "status": STATUS_RECUSADO,
                          "motivo": "Arquivo original indisponível ou com integridade inválida."})
            continue

        titulo = caminho_nome.stem or nome_seguro
        documento = Documento(
            user_team_id=vinculo.user_team_id,
            nome_original=titulo,
            extensao=extensao.lstrip(".").lower(),
            tamanho_bytes=len(conteudo),
            nivel_seguranca=nivel_seguranca,
            chave_criptografica=gerar_chave_criptografica(hash_arquivo, usuario_atual.user_id),
            hash_documento=hash_arquivo,
            caminho_storage="",
            status_processamento=STATUS_AGUARDANDO,
            cpf_censurados=0,
            fila_lote=True,
        )
        db.add(documento)
        criados.append(documento)
        itens.append({
            "nome": nome_seguro,
            "titulo": titulo,
            "doc_id": None,  # preenchido apos o flush
            "status": STATUS_AGUARDANDO,
            "motivo": None,
        })

    if not criados:
        return {
            "mensagem": "Nenhum arquivo valido foi aceito.",
            "total_recebido": len(files),
            "total_aceito": 0,
            "itens": itens,
        }

    db.commit()
    itens_aceitos = [item for item in itens if item["status"] == STATUS_AGUARDANDO]
    for documento, item in zip(criados, itens_aceitos, strict=True):
        item["doc_id"] = documento.doc_id
        registrar(
            db, request, usuario_atual.user_id, ACAO_UPLOAD,
            documento=documento, detalhe=f"lote_{STATUS_AGUARDANDO.lower()}",
        )

    for documento in criados:
        fila.agendar(processar_upload_da_fila, documento.doc_id)

    return {
        "mensagem": "Lote recebido; processamento em fila.",
        "total_recebido": len(files),
        "total_aceito": len(criados),
        "itens": itens,
    }



_MOTIVOS_FILA = {
    "original_indisponivel": "O arquivo original está ausente ou não confere com o registro.",
    "falha_processamento": "Falha ao processar o documento. Verifique a instalação e tente novamente.",
}


def _documento_do_lote(db: Session, documento: Documento) -> bool:
    if documento.fila_lote:
        return True
    # Lotes anteriores à coluna fila_lote são identificados pela auditoria.
    return db.query(LogAuditoria.doc_id).filter(
        LogAuditoria.doc_id == documento.doc_id,
        LogAuditoria.acao == ACAO_UPLOAD,
        LogAuditoria.detalhe == "lote_aguardando",
    ).first() is not None


def _pode_reprocessar(db: Session, documento: Documento, usuario: Usuario) -> bool:
    if documento.status_processamento != "ERRO" or not _documento_do_lote(db, documento):
        return False
    vinculo = db.get(UsuarioEquipe, documento.user_team_id)
    if vinculo is None:
        return False
    cargo = cargo_na_equipe(db, usuario, vinculo.team_id)
    return bool(cargo and (vinculo.user_id == usuario.user_id or cargo["nivel"] >= 2))


@router.get("/fila/status")
def status_da_fila(
    doc_ids: list[int] = Query(..., min_length=1, max_length=MAX_ARQUIVOS_POR_LOTE),
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user),
):
    """Status por documento sem servir PDFs nem revelar IDs de outros tenants."""
    itens = []
    for doc_id in dict.fromkeys(doc_ids):
        documento = buscar_documento_autorizado(db, usuario_atual, doc_id)
        if documento is None or not _documento_do_lote(db, documento):
            itens.append({"doc_id": doc_id, "status": "INDISPONIVEL", "motivo": "Documento indisponível.",
                          "pode_reprocessar": False})
            continue
        motivo = None
        if documento.status_processamento == "ERRO":
            motivo = _MOTIVOS_FILA.get(documento.erro_processamento, _MOTIVOS_FILA["falha_processamento"])
        itens.append({"doc_id": doc_id, "status": documento.status_processamento, "motivo": motivo,
                      "pode_reprocessar": _pode_reprocessar(db, documento, usuario_atual)})
    return {"itens": itens}


@router.post("/fila/{doc_id}/reprocessar", status_code=status.HTTP_202_ACCEPTED)
def reprocessar_documento(
    doc_id: int, request: Request,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user),
):
    documento = buscar_documento_autorizado(db, usuario_atual, doc_id)
    if documento is None or not _documento_do_lote(db, documento):
        raise HTTPException(404, "Documento não encontrado ou sem acesso.")
    with fila.travar_documento(db, doc_id) as adquirido:
        if not adquirido:
            raise HTTPException(409, "O documento já está em processamento.")
        documento = buscar_documento_autorizado(db, usuario_atual, doc_id)
        if documento is None:
            raise HTTPException(404, "Documento não encontrado ou sem acesso.")
        db.refresh(documento)
        if not documento.ativo:
            raise HTTPException(404, "Documento não encontrado ou sem acesso.")
        if documento.status_processamento != "ERRO":
            raise HTTPException(409, "Apenas documentos com erro podem ser reprocessados.")
        if not _pode_reprocessar(db, documento, usuario_atual):
            raise HTTPException(403, "Sem autorização para reprocessar este documento.")
        if _original_da_fila(documento) is None:
            raise HTTPException(409, _MOTIVOS_FILA["original_indisponivel"])
        documento.fila_lote = True
        documento.status_processamento = STATUS_AGUARDANDO
        documento.erro_processamento = None
        documento.caminho_storage = ""
        documento.hash_censurado = None
        documento.cpf_censurados = 0
        db.commit()
        registrar(db, request, usuario_atual.user_id, ACAO_UPLOAD,
                  documento=documento, detalhe="lote_reprocessamento")
    fila.agendar(processar_upload_da_fila, doc_id)
    return {"doc_id": doc_id, "status": STATUS_AGUARDANDO}

def _modo_exclusao():
    try:
        return "lixeira" if retencao_documentos.dias_retencao() is not None else "definitivo"
    except retencao_documentos.ConfiguracaoInvalida:
        return "indisponivel"


def _exigir_lider_documento(db, request, usuario, documento, acao):
    equipe = equipe_do_documento(db, documento)
    cargo = cargo_na_equipe(db, usuario, equipe.team_id) if equipe else None
    if not cargo or cargo["nivel"] < NIVEL_MIN_EXCLUSAO:
        registrar(db, request, usuario.user_id, acao, documento=documento, resultado=RESULTADO_NEGADO)
        raise HTTPException(403, "Somente o líder da equipe pode excluir ou restaurar documentos.")
    return equipe


def _buscar_lixeira(db, usuario, doc_id):
    documento = db.query(Documento).filter(
        Documento.doc_id == doc_id, Documento.ativo.is_(False),
        Documento.excluido_em.is_not(None), Documento.expurgo_em.is_not(None),
    ).populate_existing().first()
    if documento is None:
        return None
    equipe = equipe_do_documento(db, documento)
    if not equipe or equipe.organizacao_id != tenancy.exigir_organizacao(usuario):
        return None
    return documento if cargo_na_equipe(db, usuario, equipe.team_id) else None


@router.get("/lixeira")
def listar_lixeira(db: Session = Depends(get_db), usuario_atual: Usuario = Depends(get_current_user)):
    equipes = retencao_documentos.equipes_lideradas(db, usuario_atual)
    agora = retencao_documentos.agora_utc()
    itens = (
        db.query(Documento, Equipe)
        .join(UsuarioEquipe, UsuarioEquipe.user_team_id == Documento.user_team_id)
        .join(Equipe, Equipe.team_id == UsuarioEquipe.team_id)
        .join(Usuario, Usuario.user_id == UsuarioEquipe.user_id)
        .filter(Equipe.team_id.in_(equipes), Documento.ativo.is_(False),
                Usuario.organizacao_id == Equipe.organizacao_id,
                Documento.excluido_em.is_not(None), Documento.expurgo_em.is_not(None))
        .order_by(Documento.excluido_em.desc(), Documento.doc_id)
        .all()
    )
    return {"total": len(itens), "disponivel": bool(equipes and (itens or _modo_exclusao() == "lixeira")), "documentos": [
        {"doc_id": doc.doc_id, "nome_original": doc.nome_original,
         "equipe_nome": equipe.nome, "team_id": equipe.team_id,
         "excluido_em": iso_utc(doc.excluido_em), "expurgo_em": iso_utc(doc.expurgo_em),
         "pode_restaurar": doc.expurgo_em > agora and doc.status_processamento not in STATUS_EM_PROCESSAMENTO}
        for doc, equipe in itens
    ]}


@router.post("/{doc_id}/restaurar")
def restaurar_documento(request: Request, doc_id: int, db: Session = Depends(get_db),
                        usuario_atual: Usuario = Depends(get_current_user)):
    documento = _buscar_lixeira(db, usuario_atual, doc_id)
    if documento is None:
        registrar_acesso_negado(db, request, usuario_atual, doc_id, ACAO_RESTAURAR_DOCUMENTO)
        raise HTTPException(404, "Documento não encontrado ou sem acesso.")
    _exigir_lider_documento(db, request, usuario_atual, documento, ACAO_RESTAURAR_DOCUMENTO)
    with fila.travar_documento(db, doc_id) as adquirido:
        if not adquirido:
            raise HTTPException(409, "O documento está ocupado. Tente novamente.")
        with retencao_documentos.travar_armazenamento(db, exclusivo=True) as livre:
            if not livre:
                raise HTTPException(409, "Armazenamento em manutenção; tente novamente.")
            documento = _buscar_lixeira(db, usuario_atual, doc_id)
            if documento is None:
                raise HTTPException(404, "Documento não encontrado ou sem acesso.")
            _exigir_lider_documento(db, request, usuario_atual, documento, ACAO_RESTAURAR_DOCUMENTO)
            if documento.expurgo_em <= retencao_documentos.agora_utc() or documento.status_processamento in STATUS_EM_PROCESSAMENTO:
                raise HTTPException(409, "Documento indisponível para restauração.")
            try:
                retencao_documentos.verificar_restauracao(documento, ORIGINAIS_DIR, CENSURADOS_DIR)
            except retencao_documentos.ArquivoIndisponivel:
                registrar(db, request, usuario_atual.user_id, ACAO_RESTAURAR_DOCUMENTO,
                          documento=documento, resultado="negado", detalhe="arquivo_indisponivel_ou_alterado")
                raise HTTPException(409, "Arquivos indisponíveis ou alterados desde o arquivamento.") from None
            # A janela pode vencer durante a verificação dos bytes.
            if documento.expurgo_em <= retencao_documentos.agora_utc():
                raise HTTPException(409, "Prazo de restauração encerrado.")
            documento.ativo = True
            documento.excluido_em = documento.expurgo_em = None
            documento.hash_versao_lixeira = None
            try:
                retencao_documentos.registrar_transacao(
                    db, request, usuario_atual.user_id, ACAO_RESTAURAR_DOCUMENTO, documento=documento, detalhe="lixeira",
                )
                db.commit()
            except Exception:
                db.rollback()
                raise HTTPException(503, "Não foi possível restaurar o documento.") from None
    return {"doc_id": doc_id, "mensagem": "Documento restaurado."}


@router.delete("/{doc_id}")
def excluir_documento(
    request: Request,
    doc_id: int,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user),
    modo_esperado: Literal["lixeira", "definitivo"] | None = None,
):
    """Exclusão física por padrão; lixeira somente com retenção configurada."""
    documento = buscar_documento_autorizado(db, usuario_atual, doc_id)
    if not documento:
        registrar_acesso_negado(db, request, usuario_atual, doc_id, ACAO_EXCLUIR_DOCUMENTO)
        raise HTTPException(404, "Documento não encontrado ou sem acesso.")
    _exigir_lider_documento(db, request, usuario_atual, documento, ACAO_EXCLUIR_DOCUMENTO)
    with fila.travar_documento(db, doc_id) as adquirido:
        if not adquirido:
            raise HTTPException(409, "O documento está ocupado. Tente novamente.")
        documento = buscar_documento_autorizado(db, usuario_atual, doc_id)
        if documento is None:
            raise HTTPException(404, "Documento não encontrado ou sem acesso.")
        db.refresh(documento)
        if not documento.ativo:
            raise HTTPException(404, "Documento não encontrado ou sem acesso.")
        equipe = _exigir_lider_documento(db, request, usuario_atual, documento, ACAO_EXCLUIR_DOCUMENTO)
        if documento.status_processamento in STATUS_EM_PROCESSAMENTO:
            raise HTTPException(409, "O documento ainda está sendo processado. Tente de novo em instantes.")
        try:
            dias = retencao_documentos.dias_retencao()
        except retencao_documentos.ConfiguracaoInvalida:
            raise HTTPException(503, "Política de retenção indisponível.") from None
        modo = "lixeira" if dias is not None else "definitivo"
        if modo_esperado is not None and modo_esperado != modo:
            raise HTTPException(409, "A política de exclusão mudou. Abra os detalhes e confirme novamente.")
        if dias is not None:
            with retencao_documentos.travar_armazenamento(db, exclusivo=True) as livre:
                if not livre:
                    raise HTTPException(409, "Armazenamento em manutenção; tente novamente.")
                documento.hash_versao_lixeira = retencao_documentos.fingerprint_arquivamento(documento, CENSURADOS_DIR)
                aprovacao_desmascaramento.revogar_documento(db, doc_id)
                documento.ativo = False
                documento.excluido_em = retencao_documentos.agora_utc()
                documento.expurgo_em = documento.excluido_em + timedelta(days=dias)
                prazo = iso_utc(documento.expurgo_em)
                try:
                    retencao_documentos.registrar_transacao(
                        db, request, usuario_atual.user_id, ACAO_EXCLUIR_DOCUMENTO,
                        documento=documento, detalhe="lixeira",
                    )
                    db.commit()
                except Exception:
                    db.rollback()
                    raise HTTPException(503, "Não foi possível mover o documento para a lixeira.") from None
                return {"mensagem": "Documento movido para a lixeira.", "doc_id": doc_id,
                        "arquivos_apagados": 0, "modo": "lixeira", "expurgo_em": prazo}

        with retencao_documentos.travar_armazenamento(db, exclusivo=True) as livre:
            if not livre:
                raise HTTPException(409, "Armazenamento em manutenção; tente novamente.")
            hash_documento = documento.hash_documento
            team_id = equipe.team_id
            db.query(LogAuditoria).filter(LogAuditoria.doc_id == doc_id).update(
                {LogAuditoria.doc_id: None}, synchronize_session=False
            )
            db.delete(documento)
            db.commit()
            # Manter comportamento legado; só apagar após commit e preservar
            # todas as referências, inclusive a lixeira de outra equipe.
            arquivos_apagados, falhas = retencao_documentos.apagar_sem_referencias(
                db, hash_documento, ORIGINAIS_DIR, CENSURADOS_DIR)
            registrar(db, request, usuario_atual.user_id, ACAO_EXCLUIR_DOCUMENTO, team_id=team_id,
                      resultado="erro" if falhas else "sucesso",
                      detalhe="remocao_arquivos_incompleta" if falhas else None)
        return {"mensagem": "Documento excluído.", "doc_id": doc_id,
                "arquivos_apagados": arquivos_apagados, "modo": "definitivo",
                "falhas_arquivos": falhas}


@router.post("/salvar-censurado", status_code=status.HTTP_201_CREATED)
@retencao_documentos.proteger_escrita
async def salvar_documento_censurado(
    request: Request,
    file: UploadFile = File(...),
    titulo: str = Form(...),
    nivel_seguranca: int = Form(...),
    observacoes: str = Form(""),
    teams: str = Form(...),  # JSON array de team_ids como string
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user)
):
    """
    Salva um documento censurado nas equipes selecionadas.

    - file: arquivo do documento
    - titulo: nome final do documento
    - nivel_seguranca: nível de proteção (1-4)
    - observacoes: notas internas
    - teams: array JSON de team_ids (ex: "[1, 2, 3]")
    """

    try:
        team_ids = normalizar_team_ids(teams)

        # Validar nível de segurança
        if nivel_seguranca < 1 or nivel_seguranca > 4:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Nível de segurança inválido (1-4)."
            )

        # Ler e validar arquivo
        conteudo_arquivo, caminho_nome = await ler_e_validar_upload(
            file, Path(file.filename or "")
        )

        extensao = caminho_nome.suffix.lower() or ".pdf"

        # Gerar hash do arquivo
        hash_arquivo = gerar_hash_arquivo(conteudo_arquivo)

        # Gerar caminho de armazenamento
        nome_arquivo = f"{hash_arquivo}{extensao}"
        caminho_arquivo = CENSURADOS_DIR / nome_arquivo

        # Validar TODAS as equipes antes de gravar qualquer coisa em disco:
        # caso contrario um 403 no meio do loop deixa arquivo orfao no storage.
        vinculos = []
        for team_id in team_ids:
            usuario_equipe = equipe_do_usuario(db, usuario_atual, team_id)

            if not usuario_equipe:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Você não faz parte da equipe {team_id}."
                )
            vinculos.append(usuario_equipe)

        # Salvar arquivo
        try:
            integridade.gravar_sem_sobrescrever(caminho_arquivo, conteudo_arquivo, hash_arquivo)
        except integridade.IntegridadeInvalida:
            emitir_operacional("integridade_ingestao", "negado")
            raise HTTPException(409, "Arquivo censurado indisponível ou com integridade inválida.") from None

        # Salvar documento para cada equipe selecionada
        documentos_criados = []
        documentos_novos = []
        chave_cripto = gerar_chave_criptografica(hash_arquivo, usuario_atual.user_id)

        for team_id, usuario_equipe in zip(team_ids, vinculos, strict=True):
            # Criar registro de Documento
            novo_documento = Documento(
                user_team_id=usuario_equipe.user_team_id,
                nome_original=titulo,
                extensao=extensao.lstrip(".").lower(),
                tamanho_bytes=len(conteudo_arquivo),
                nivel_seguranca=nivel_seguranca,
                chave_criptografica=chave_cripto,
                hash_documento=hash_arquivo,
                hash_censurado=hash_arquivo,
                caminho_storage=str(caminho_arquivo),
                status_processamento="CONCLUIDO"
            )

            db.add(novo_documento)
            documentos_novos.append(novo_documento)
            documentos_criados.append({
                "team_id": team_id,
                "titulo": titulo,
                "nivel_seguranca": nivel_seguranca
            })

        # Commit único para todas as mudanças
        db.commit()
        for novo_documento in documentos_novos:
            registrar(db, request, usuario_atual.user_id, ACAO_UPLOAD_CENSURADO, documento=novo_documento)

        return {
            "mensagem": "Documento censurado salvo com sucesso.",
            "arquivo_hash": hash_arquivo,
            "documentos_criados": len(documentos_criados),
            "detalhes": documentos_criados
        }

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erro ao salvar documento."
        ) from e

@router.get("/listar/{team_id}")
async def listar_documentos_equipe(
    request: Request,
    team_id: int,
    db: Session = Depends(get_db),
    usuario_atual: Usuario = Depends(get_current_user)
):
    """Lista todos os documentos de uma equipe para quem e membro dela.

    Matriz de acesso (PI-III #87): todo membro ve os documentos da equipe,
    nao so os que ele enviou; quem esta fora recebe 404, como nas demais
    rotas de documento (403 confirmaria que a equipe existe).
    """
    if not cargo_na_equipe(db, usuario_atual, team_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Equipe não encontrada ou sem acesso.",
        )

    documentos = (
        db.query(Documento)
        .join(UsuarioEquipe, UsuarioEquipe.user_team_id == Documento.user_team_id)
        .join(Usuario, Usuario.user_id == UsuarioEquipe.user_id)
        .filter(UsuarioEquipe.team_id == team_id, Documento.ativo.is_(True),
                Usuario.organizacao_id == usuario_atual.organizacao_id)
        .order_by(Documento.doc_id)
        .all()
    )

    registrar(db, request, usuario_atual.user_id, ACAO_LISTAR_DOCUMENTOS)

    return {
        "total": len(documentos),
        "documentos": [
            {
                "doc_id": d.doc_id,
                "nome": d.nome_original,
                "tamanho": d.tamanho_bytes,
                "nivel_seguranca": d.nivel_seguranca,
                "status": d.status_processamento,
                "criado_em": iso_utc(d.criado_em),
            }
            for d in documentos
        ]
    }


def fabrica_sessao_trabalho() -> Session:
    """Sessao do worker da fila, isolada da requisicao que ja respondeu.

    Monkeypatch pelos testes: a fila sincrona deles precisa de uma sessao
    ligada ao banco de teste (e que sobreviva ate a proxima requisicao), e
    nao a SessionLocal de producao, que aponta para outro banco.
    """
    from app.database import SessionLocal

    return SessionLocal()


def _original_da_fila(documento: Documento) -> Path | None:
    """Confere a origem por hash registrado, inclusive extensões legadas."""
    try:
        caminho = integridade.original_exato(documento, ORIGINAIS_DIR)
        integridade.exigir_hash(caminho, documento.hash_documento)
        return caminho
    except integridade.IntegridadeInvalida:
        return None


def recuperar_fila() -> None:
    """Reagenda tarefas persistidas; o lock do worker evita duplicação."""
    db = fabrica_sessao_trabalho()
    try:
        ids = [doc.doc_id for doc in db.query(Documento).filter(
            Documento.ativo.is_(True), Documento.status_processamento.in_(STATUS_EM_PROCESSAMENTO),
        ).all() if _documento_do_lote(db, doc)]
    finally:
        db.close()
    for doc_id in ids:
        fila.agendar(processar_upload_da_fila, doc_id, True)


def processar_upload_da_fila(doc_id: int, retomar: bool = False) -> None:
    """Processa no mesmo registro, sob lock, inclusive após interrupção."""
    db = fabrica_sessao_trabalho()
    try:
        with fila.travar_documento(db, doc_id) as adquirido:
            if not adquirido:
                return
            documento = db.get(Documento, doc_id)
            permitidos = STATUS_EM_PROCESSAMENTO if retomar else (STATUS_AGUARDANDO,)
            if (documento is None or not documento.ativo or documento.status_processamento not in permitidos
                    or not _documento_do_lote(db, documento)):
                return
            novos = []
            try:
                documento.fila_lote = True
                documento.status_processamento = "PROCESSANDO"
                documento.erro_processamento = None
                documento.caminho_storage = ""
                documento.hash_censurado = None
                db.commit()
                equipe = equipe_do_documento(db, documento)
                if equipe is None:
                    raise ValueError("Vínculo da fila indisponível")
                niveis = politica_niveis.niveis_da_equipe(db, equipe.team_id)
                db.query(DadoSensivel).filter(DadoSensivel.doc_id == doc_id).delete(synchronize_session=False)
                documento.cpf_censurados = 0
                with retencao_documentos.travar_armazenamento(db) as livre:
                    if not livre:
                        db.rollback()
                        _marcar_erro_da_fila(db, doc_id)
                        return
                    # Mesmo original compartilhado pode mudar entre pedidos;
                    # o scanner só recebe uma cópia privada conferida.
                    try:
                        original = integridade.snapshot_original(documento, ORIGINAIS_DIR)
                    except integridade.IntegridadeInvalida:
                        emitir_operacional("integridade_processamento_lote", "negado", doc_id=doc_id)
                        db.rollback()
                        _marcar_erro_da_fila(db, doc_id, "original_indisponivel")
                        return
                    digest = documento.hash_documento
                    with original, tempfile.TemporaryDirectory(prefix=".fila-", dir=CENSURADOS_DIR) as pasta:
                        staging = Path(pasta)
                        resultado = get_scanner().scan_and_save(
                            file_path=str(original.caminho), db=db, user_team_id=documento.user_team_id,
                            nome_original=documento.nome_original, nivel_seguranca=documento.nivel_seguranca,
                            dir_original=ORIGINAIS_DIR, dir_censurado=staging,
                            niveis=niveis, documento=documento,
                        )
                        if (documento.status_processamento != "CONCLUIDO" or not documento.caminho_storage
                                or documento.hash_documento != digest or resultado["hash"] != digest):
                            raise integridade.IntegridadeInvalida("saida_invalida")
                        novos.append(integridade.instalar_tarjado(
                            documento, Path(documento.caminho_storage), staging, CENSURADOS_DIR))
                    db.commit()
            except Exception:
                emitir_operacional("processar_documento_lote", "erro", doc_id=doc_id)
                db.rollback()
                _remover_saidas_nao_referenciadas(db, novos)
                _marcar_erro_da_fila(db, doc_id)
    finally:
        db.close()


def _marcar_erro_da_fila(db: Session, doc_id: int, motivo: str = "falha_processamento") -> None:
    documento = db.get(Documento, doc_id)
    if documento is not None:
        documento.fila_lote = True
        documento.status_processamento = "ERRO"
        documento.erro_processamento = motivo
        documento.caminho_storage = ""
        documento.hash_censurado = None
    db.commit()
