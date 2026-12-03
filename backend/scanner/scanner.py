import hashlib
import hmac
import json
import os
import re
from pathlib import Path

import bcrypt
import pdfplumber
import pytesseract
from PIL import ImageDraw
from sqlalchemy.orm import Session

from app.core.logs_operacionais import emitir_operacional
from app.models.dado_sensivel import DadoSensivel
from app.models.documentos import Documento
from scanner.coordenadas import (
    ESPACO_PDF,
    ESPACO_PIXEL,
    aplicar_margem,
    normalizar,
    para_pixels,
    para_pontos,
)
from scanner.gemini_demo import achados_para_arquivo, achados_para_hash
from scanner.patterns import (
    CARTAO_PATTERN,
    CEP_PATTERN,
    CID10_PATTERN,
    CNH_PATTERN,
    CNS_PATTERN,
    CPF_PATTERN,
    CRM_PATTERN,
    DATA_NASC_PATTERN,
    EMAIL_MASK,
    EMAIL_PATTERN,
    PHONE_DETECTION_PATTERN,
    RG_PATTERN,
    increment_cpf_count,
    mask_cpf,
    mask_email,
    mask_phone,
    valor_detectado,
)
from scanner.redaction import draw_email_mask, draw_structured_mask
from scanner.validadores import VALIDADORES

# OCR. Pagina sem texto extraivel (PDF escaneado) passa pelo Tesseract. No
# Windows o instalador nao poe o executavel no PATH: o caminho vem de
# TESSERACT_CMD ou da pasta padrao de instalacao.
CAMINHOS_PADRAO_TESSERACT = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
]


def configurar_tesseract() -> None:
    caminho = os.getenv("TESSERACT_CMD", "").strip()
    if caminho:
        pytesseract.pytesseract.tesseract_cmd = caminho
        return
    for padrao in CAMINHOS_PADRAO_TESSERACT:
        if os.path.exists(padrao):
            pytesseract.pytesseract.tesseract_cmd = padrao
            return


configurar_tesseract()


class OcrIndisponivel(RuntimeError):
    """O PDF precisa de OCR e o Tesseract (ou o idioma portugues) falta."""


def _ocr(imagem):
    """Texto e posicoes das palavras; erro de instalacao vira OcrIndisponivel."""
    try:
        texto = pytesseract.image_to_string(imagem, lang='por', timeout=30)
        dados = pytesseract.image_to_data(imagem, lang='por', output_type=pytesseract.Output.DICT, timeout=30)
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrIndisponivel(
            "Este PDF parece ser um documento escaneado (imagem) e precisa de "
            "reconhecimento de texto (OCR), mas o Tesseract não está instalado "
            "no servidor."
        ) from exc
    except pytesseract.TesseractError as exc:
        if "language" not in str(exc).lower():
            raise
        raise OcrIndisponivel(
            "Este PDF parece ser um documento escaneado (imagem) e precisa de "
            "reconhecimento de texto (OCR), mas o idioma português do Tesseract "
            "não está instalado no servidor."
        ) from exc
    except RuntimeError:
        raise OcrIndisponivel("O OCR não pôde concluir o reconhecimento no prazo previsto.") from None
    # As duas chamadas do Tesseract devem descrever os mesmos tokens; uma
    # leitura sem posicoes correspondentes nao permite provar cobertura.
    if " ".join(texto.split()) != _texto_ocr(dados):
        raise NenhumaMascaraAplicavel("Texto e coordenadas OCR divergentes.")
    return texto, dados


class NenhumaMascaraAplicavel(ValueError):
    """Nao foi possivel comprovar cobertura de todas as ocorrencias protegidas.

    O chamador deve recusar a entrega ou usar a versao integralmente censurada.
    """


def _tokens_ocr(dados):
    try:
        return [(i, str(v).strip()) for i, v in enumerate(dados["text"]) if str(v).strip()]
    except (TypeError, KeyError) as exc:
        raise NenhumaMascaraAplicavel("Posicoes OCR invalidas.") from exc


def _texto_ocr(dados):
    return " ".join(t for _, t in _tokens_ocr(dados))


def _ocorrencias_ocr(valor, dados):
    """Mapeia a expressao completa a tokens consecutivos, inclusive curtos.

    Cada ocorrencia retorna todas as caixas dos tokens que a contem. Nao
    aproxima uma expressao por palavras soltas, o que deixava partes visiveis.
    """
    tokens = _tokens_ocr(dados)
    texto = " ".join(t for _, t in tokens)
    spans = []
    pos = 0
    for i, token in tokens:
        spans.append((i, pos, pos + len(token)))
        pos += len(token) + 1
    ocorrencias = []
    for m in re.finditer(re.escape(" ".join(valor.split())), texto):
        caixas = []
        for i, inicio, fim in spans:
            if inicio >= m.end() or fim <= m.start():
                continue
            try:
                x, y = float(dados["left"][i]), float(dados["top"][i])
                caixas.append([x, y, x + float(dados["width"][i]), y + float(dados["height"][i])])
            except (TypeError, KeyError, IndexError, ValueError, OverflowError) as exc:
                raise NenhumaMascaraAplicavel("Posicoes OCR invalidas.") from exc
        ocorrencias.append(caixas)
    return ocorrencias


def _contagem_texto(texto, valor):
    return len(list(re.finditer(re.escape(" ".join(valor.split())), " ".join(texto.split()))))


def _limites_pagina(page):
    # As coordenadas PDF sao absolutas; o raster usa o CropBox visivel.
    return getattr(page, "cropbox", (0, 0, float(page.width), float(page.height)))


def _caixa_visivel(coord, espaco, limites, tamanho_raster=None):
    """Valida a caixa contra a area efetivamente desenhada."""
    x0, top, x1, bottom = limites
    if espaco == ESPACO_PIXEL:
        largura, altura = x1 - x0, bottom - top
        if tamanho_raster is not None:
            largura, altura = para_pontos([0, 0, *tamanho_raster], ESPACO_PIXEL)[2:]
        return normalizar(coord, espaco, largura, altura)
    if espaco != ESPACO_PDF:
        return None
    try:
        a, b, c, d = para_pontos(coord, espaco)
    except ValueError:
        return None
    return normalizar([a - x0, b - top, c - x0, d - top], espaco, x1 - x0, bottom - top)


def _desempacotar_caixa(item) -> tuple:
    """(coordenadas, espaco) a partir do que a rota montou.

    Aceita a forma antiga (so a coordenada), em que o espaco e `pdf`.
    """
    if (isinstance(item, list | tuple) and len(item) == 2
            and isinstance(item[1], str)):
        return item[0], item[1]
    return item, ESPACO_PDF


# (nivel_requerido, tipo_entidade) por entidade do NER.
#
# `nivel_requerido` e o cargo minimo que enxerga o dado: 1 supervisor+ ve tudo,
# 3 so o lider. Onde o regex ja cobre o mesmo dado, o nivel e o MESMO, para
# que o mesmo CPF chegue com o mesmo nivel seja encontrado por regex ou pelo
# NER — senao a mesma entidade teria dois niveis e a descensura_partial ficaria
# dependente de qual detector/views primeiro.
MAPA_ENTIDADES_NER = {
    'PESSOA': (2, 'PESSOA'),
    'ORGANIZACAO': (1, 'EMPRESA'),
    'LOCAL': (1, 'LOCAL'),
    'ENDERECO': (2, 'ENDERECO'),
    'CEP': (1, 'ENDERECO'),
    'NUMERO_PROCESSO': (1, 'PROCESSO'),
    'LEGISLACAO': (1, 'LEGISLACAO'),
    'JURISPRUDENCIA': (1, 'JURISPRUDENCIA'),
    'EVENTO': (1, 'EVENTO'),
    'TEMPO': (1, 'TEMPO'),
    'VALOR': (2, 'VALOR'),
    'CPF': (3, 'CPF'),
    'CNPJ': (1, 'CNPJ'),
    'TELEFONE': (2, 'TELEFONE'),
    'EMAIL': (2, 'EMAIL'),
    'RG': (3, 'RG'),
    'CNH': (3, 'CNH'),
    'PLACA_VEICULO': (2, 'PLACA'),
    'DATA_NASCIMENTO': (2, 'DATA_NASC'),
}

# Entidades que o modelo emite e que nao entram no mapa. `TEMPO` e `VALOR`
# guardam nivel 1/2; `''` e o rotulo que o tokenizer usa para token sem
# entidade. Nenhuma outra pode ser somada aqui sem escrever o motivo: entidade
# treinada e descartada em silencio e o tipo de bug que so aparece quando o
# documento some da tela de alguém.
# {"": "rotulo vazio do tokenizer"}
ENTIDADES_DESCARTADAS = {
    "": "rotulo vazio do tokenizer",
}


def entidades_saidas_do_modelo(model_folder: str = None) -> set:
    """Rótulos de entidade que o modelo carregado pode emitir."""
    if model_folder is None:
        model_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "safemask-ner")
    caminho = os.path.join(model_folder, "config.json")
    if not os.path.exists(caminho):
        return set()
    try:
        with open(caminho, encoding="utf-8") as fh:
            config = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return set()

    rotulos = set()
    for rotulo in config.get("id2label", {}).values():
        # "B-PESSOA" / "I-PESSOA" -> "PESSOA"
        partes = str(rotulo).split("-", 1)
        if len(partes) == 2:
            rotulos.add(partes[1])
    return rotulos


def entidades_sem_mapa(model_folder: str = None) -> set:
    """Entidades que o modelo emite e que nenhuma regra aceita.

    Vira um erro em vez de um silencio: se um retraining acrescentar uma
    entidade, o scanner precisa avisar.
    """
    Known = set(MAPA_ENTIDADES_NER) | set(ENTIDADES_DESCARTADAS)
    return {e for e in entidades_saidas_do_modelo(model_folder)
            if e and e not in Known}


# Trecho acrescentado a mao na revisao das tarjas. Nivel 3 por padrao: a
# pessoa marcou porque e sensivel, e a parcial so o revela ao lider.
TIPO_MANUAL = "MANUAL"
NIVEL_MANUAL = 3

# Modo antigo das datas: toda data dd/mm/aaaa, so com SAFEMASK_DETECTAR_DATAS=1.
DATA_ANTIGA_PATTERN = r'\b\d{2}/\d{2}/\d{4}\b'


def detectar_datas() -> bool:
    """True quando SAFEMASK_DETECTAR_DATAS=1 liga o modo antigo (toda data).

    O padrao antigo casava qualquer data dd/mm/aaaa, e em documento oficial a
    vigencia, a assinatura e a publicacao eram tarjadas como data de
    nascimento. Sem a variavel, vale a deteccao pelo contexto
    (DATA_NASC_PATTERN), conferida por `data_nascimento_valida`.
    """
    return os.getenv("SAFEMASK_DETECTAR_DATAS", "").strip().lower() in {"1", "true", "sim"}


def configuracoes_regex() -> dict:
    """Padroes e nivel de cada entidade detectavel por regex.

    Fora da classe de proposito: ler os niveis nao deve exigir carregar o
    modelo NER (centenas de MB), e e assim que o teste de paridade entre regex
    e NER consegue verificar sem instanciar o scanner.
    """
    return {
        "CPF": {"pattern": CPF_PATTERN.pattern, "level": 3},
        # CNPJ numerico ou alfanumerico: letras maiusculas nos 12 primeiros
        # caracteres, DV sempre numerico (validadores.cnpj_valido).
        "CNPJ": {"pattern": r'\b[0-9A-Z]{2}\.[0-9A-Z]{3}\.[0-9A-Z]{3}/[0-9A-Z]{4}-\d{2}\b', "level": 1},
        "EMAIL": {"pattern": EMAIL_PATTERN.pattern, "level": 2},
        "TELEFONE": {"pattern": PHONE_DETECTION_PATTERN.pattern, "level": 2},
        "CNS": {"pattern": CNS_PATTERN.pattern, "level": 3},
        "CID10": {"pattern": CID10_PATTERN.pattern, "level": 3},
        "CRM": {"pattern": CRM_PATTERN.pattern, "level": 3},
        "RG": {"pattern": RG_PATTERN.pattern, "level": 3},
        # CNH (DV do Denatran) e cartao (Luhn), conferidos em validadores (#83).
        # Nivel 3, o mesmo do CPF e do CNH que o NER ja emite.
        "CNH": {"pattern": CNH_PATTERN.pattern, "level": 3},
        "CARTAO": {"pattern": CARTAO_PATTERN.pattern, "level": 3},
        "PROCESSO": {"pattern": r'\b\d{7}-\d{2}\.\d{4}\.\d\.\d{2}\.\d{4}\b|\b\d{3}/\d\.\d{2}\.\d{7}-\d\b', "level": 1},
        # Pelo contexto; o modo antigo (toda data) so com a variavel.
        "DATA_NASC": {
            "pattern": DATA_ANTIGA_PATTERN if detectar_datas() else DATA_NASC_PATTERN.pattern,
            "level": 2,
        },
        # CEP: 00000-000, 00.000-000 ou 8 digitos depois de "CEP" (#83). O NER
        # deveria achar, mas na pratica nao emite a entidade CEP nesta versao
        # do modelo; sem regex o CEP ficava visivel. Continua no tipo ENDERECO.
        "ENDERECO": {"pattern": CEP_PATTERN.pattern, "level": 1},
    }


class DocumentScanner:
    def __init__(self, model_folder: str = None):
        if model_folder is None:
            model_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "safemask-ner")

        self.ia = None
        modelo_existe = os.path.exists(os.path.join(model_folder, "model.safetensors")) or \
            os.path.exists(os.path.join(model_folder, "pytorch_model.bin"))

        if not modelo_existe:
            emitir_operacional("modelo_ner_ausente", "erro")
        else:
            try:
                emitir_operacional("iniciar_carregamento_ner")
                # Import tardio: `transformers` arrasta torch (centenas de MB) e
                # baixa a memoria do container mesmo quando o NER nao e usado.
                from transformers import pipeline

                self.ia = pipeline(
                    "token-classification",
                    model=model_folder,
                    tokenizer=model_folder,
                    aggregation_strategy="simple"
                )
                emitir_operacional("carregar_modelo_ner")
            except Exception:
                emitir_operacional("carregar_modelo_ner", "erro")
                self.ia = None
                emitir_operacional("scanner_somente_regex")

        sem_mapa = entidades_sem_mapa(model_folder)
        if sem_mapa:
            emitir_operacional("modelo_ner_sem_mapa", "erro")

        self.regex_config = configuracoes_regex()

    @staticmethod
    def _localizar_ocorrencias(page, valor, usando_ocr, ocr_data, texto_pagina,
                               tamanho_raster=None, flexivel=False):
        """Encontra e valida todas as caixas numa fonte de leitura."""
        espaco = ESPACO_PIXEL if usando_ocr else ESPACO_PDF
        if usando_ocr:
            ocorrencias = _ocorrencias_ocr(valor, ocr_data)
        else:
            padrao = r"\s+".join(re.escape(p) for p in valor.split()) if flexivel else re.escape(valor)
            ocorrencias = [
                [[res["x0"], res["top"], res["x1"], res["bottom"]]]
                for res in page.search(padrao)
            ]
        esperadas = _contagem_texto(texto_pagina, valor) if texto_pagina is not None else None
        if esperadas is not None and len(ocorrencias) != esperadas:
            raise NenhumaMascaraAplicavel("Nao foi possivel mapear todas as ocorrencias.")
        limites = _limites_pagina(page)
        if any(not ocorrencia for ocorrencia in ocorrencias) or any(
            _caixa_visivel(c, espaco, limites, tamanho_raster) is None
            for ocorrencia in ocorrencias for c in ocorrencia
        ):
            raise NenhumaMascaraAplicavel("Uma ou mais caixas dos achados sao invalidas.")
        return ocorrencias

    @staticmethod
    def _persistir_caixas(db, doc_id, page_num, valor, tipo, nivel, caixas):
        valor_hash = bcrypt.hashpw(valor.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        for coord, espaco in caixas:
            db.add(DadoSensivel(
                doc_id=doc_id, tipo_entidade=tipo, conteudo_hash=valor_hash,
                pagina=page_num, coordenadas=[round(float(v), 3) for v in coord],
                espaco_coordenadas=espaco, nivel_requerido=nivel,
            ))

    def _salvar_dado(self, db, doc_id, page, page_num, texto_secreto, entity_type, level,
                      usando_ocr=False, ocr_data=None, texto_pagina=None, tamanho_raster=None):
        """Persiste todas as caixas; cobertura incompleta impede gerar o PDF."""
        espaco = ESPACO_PIXEL if usando_ocr else ESPACO_PDF
        ocorrencias = self._localizar_ocorrencias(
            page, texto_secreto, usando_ocr, ocr_data, texto_pagina, tamanho_raster,
        )
        if not ocorrencias:
            if entity_type == TIPO_MANUAL and texto_pagina is not None:
                return 0, []
            raise NenhumaMascaraAplicavel("Nao foi possivel mapear todas as ocorrencias.")
        coordenadas = [c for ocorrencia in ocorrencias for c in ocorrencia]
        self._persistir_caixas(db, doc_id, page_num, texto_secreto, entity_type, level,
                               [(c, espaco) for c in coordenadas])
        return len(coordenadas), coordenadas

    @staticmethod
    def _leituras_pagina(page, texto, img_pagina=None):
        """Texto pesquisável e OCR visual são complementares em páginas mistas.

        Cada leitura conserva o próprio espaço de coordenadas. O caminho de
        texto puro ou de digitalizado puro continua sendo o anterior.
        """
        hibrida = bool(texto and texto.strip() and page.images)
        if hibrida or not texto or len(texto.strip()) < 20:
            raster = img_pagina if img_pagina is not None else page.to_image(resolution=150)
            texto_ocr, dados = _ocr(raster.original)
            if hibrida:
                if not texto_ocr.strip():
                    raise NenhumaMascaraAplicavel("OCR sem texto em pagina hibrida.")
                return [(texto, None), (texto_ocr, dados)], raster
            return [(texto_ocr, dados)], raster
        return [(texto, None)], img_pagina

    def _mapear_hibrido(self, page, raster, valor, leituras):
        """Une caixas. Só remove OCR redundante se a tarja PDF já cobre tudo."""
        tamanho = raster.original.size
        texto_pdf, _ = leituras[0]
        texto_ocr, dados = leituras[1]
        pdf = self._localizar_ocorrencias(page, valor, False, None, texto_pdf, tamanho, flexivel=True)
        ocr = self._localizar_ocorrencias(page, valor, True, dados, texto_ocr, tamanho)
        caixas = [(c, ESPACO_PDF) for oc in pdf for c in oc]
        # A área realmente pintada, com a margem protetora, não uma
        # aproximação por igualdade de texto ou simples interseção.
        coberturas = [self._limites_caixa_pil(raster, c, ESPACO_PDF) for c, _ in caixas]
        ocorrencias = len(pdf)
        for oc in ocr:
            regioes = [self._limites_caixa_pil(raster, c, ESPACO_PIXEL) for c in oc]
            redundante = any(
                all(a <= x0 and b <= y0 and c >= x1 and d >= y1 for x0, y0, x1, y1 in regioes)
                for a, b, c, d in coberturas
            )
            if not redundante:
                ocorrencias += 1
                caixas.extend((c, ESPACO_PIXEL) for c in oc)
        return ocorrencias, caixas

    def _salvar_achado(self, db, doc_id, page, page_num, valor, tipo, nivel, leituras, raster):
        if len(leituras) == 1:
            texto, dados = leituras[0]
            usando_ocr = dados is not None
            count, coords = self._salvar_dado(
                db, doc_id, page, page_num, valor, tipo, nivel,
                usando_ocr, dados, texto_pagina=texto, tamanho_raster=raster.original.size,
            )
            return count, [(c, ESPACO_PIXEL if usando_ocr else ESPACO_PDF) for c in coords]
        _, caixas = self._mapear_hibrido(page, raster, valor, leituras)
        if not caixas:
            if tipo == TIPO_MANUAL:
                return 0, []
            raise NenhumaMascaraAplicavel("Nao foi possivel mapear achado hibrido.")
        self._persistir_caixas(db, doc_id, page_num, valor, tipo, nivel, caixas)
        return len(caixas), caixas

    def _achados_leituras(self, leituras, page_num, hash_arquivo=None):
        """Identidade de revisão única por tipo e valor (não por detector)."""
        if len(leituras) == 1:
            return self._achados_da_pagina(leituras[0][0], page_num)
        # IDs estáveis mesmo se o OCR reconhecer valores em ordem diferente
        # entre prévia e upload. A chave com domínio próprio evita expor
        # hashes adivinháveis de dados pessoais; o arquivo limita o replay.
        from app.core.security import SECRET_KEY

        chave_id = hmac.digest(SECRET_KEY.encode(), b"safemask/revisao/hibrido/v1", "sha256")
        achados = []
        vistos = set()
        for texto, _ in leituras:
            for _, tipo, valor in self._achados_da_pagina(texto, page_num):
                chave = tipo, " ".join(valor.split())
                if chave in vistos:
                    continue
                vistos.add(chave)
                mensagem = json.dumps([hash_arquivo, page_num, *chave], ensure_ascii=False).encode()
                ident = f"p{page_num}-H-{hmac.digest(chave_id, mensagem, 'sha256').hex()[:24]}"
                achados.append((ident, tipo, valor))
        return achados

    @staticmethod
    def _limites_caixa_pil(img_pagina, coord, espaco, margem=2):
        """Mesmos limites raster usados para pintar e detectar sobreposicao."""
        # Normaliza a ordem antes da margem (uma caixa invertida nao pode
        # perder as bordas que seriam protegidas).
        x0, top, x1, bottom = para_pontos(coord, espaco)
        x0, x1 = sorted((x0, x1))
        top, bottom = sorted((top, bottom))
        pontos = aplicar_margem([x0, top, x1, bottom], ESPACO_PDF, margem=margem)
        # O OCR ja esta no raster final. Reprojetar seus pixels como pontos
        # aplica indevidamente o deslocamento do CropBox.
        if espaco == ESPACO_PIXEL:
            px0, ptop, px1, pbottom = para_pixels(pontos, ESPACO_PDF)
        else:
            x0, top, x1, bottom = pontos
            px0, ptop = img_pagina._reproject((x0, top))
            px1, pbottom = img_pagina._reproject((x1, bottom))
        px0, px1 = sorted((px0, px1))
        ptop, pbottom = sorted((ptop, pbottom))
        px0, ptop = max(0, px0), max(0, ptop)
        px1 = min(img_pagina.original.width - 1, px1)
        pbottom = min(img_pagina.original.height - 1, pbottom)
        if px1 <= px0 or pbottom <= ptop:
            raise NenhumaMascaraAplicavel("A caixa nao cobre pixels do raster.")

        return px0, ptop, px1, pbottom

    def _desenhar_caixa_pil(
        self,
        img_pagina,
        coord: list,
        structured_mask: str | None = None,
        espaco: str = ESPACO_PDF,
    ):
        """Cobre as coordenadas com tarja opaca ou mascara estruturada."""
        px0, ptop, px1, pbottom = self._limites_caixa_pil(img_pagina, coord, espaco)
        if structured_mask == EMAIL_MASK:
            draw_email_mask(img_pagina.original, (px0, ptop, px1, pbottom))
            return
        if structured_mask:
            draw_structured_mask(
                img_pagina.original,
                (px0, ptop, px1, pbottom),
                structured_mask,
            )
            return

        ImageDraw.Draw(img_pagina.original).rectangle(
            [px0, ptop, px1, pbottom], fill="black"
        )

    def _desenhar_tarjas_pagina(self, img_pagina, tarjas):
        """Resolve conflitos entre caixas antes de pintar a pagina.

        Uma mascara que reproduz caracteres reais (telefone) nao pode
        recoloca-los em outra posicao se sua caixa sobrepoe outro achado
        protegido. Usa tarja opaca nesse conflito, sem mudar os itens/cargos.
        A mascara fixa de email nao divulga caracteres e e pintada por ultimo.
        """
        # A margem de desenho pode tocar caixas de linhas/colunas vizinhas.
        # Compare a area real dos achados, nao a margem protetora adicional.
        caixas = [self._limites_caixa_pil(img_pagina, coord, espaco, margem=0)
                  for coord, espaco, _, _ in tarjas]

        def sobrepoe(a, b):
            return (a[0] < b[2] and b[0] < a[2]
                    and a[1] < b[3] and b[1] < a[3])

        # Ordenacao estavel: preserve a ordem usual de outras mascaras.
        for i in sorted(range(len(tarjas)), key=lambda i: tarjas[i][2] == EMAIL_MASK):
            coord, espaco, mascara, grupo = tarjas[i]
            if mascara and any(c.isalnum() for c in mascara) and any(
                outro_grupo != grupo and sobrepoe(caixas[i], caixas[j])
                for j, (_, _, _, outro_grupo) in enumerate(tarjas)
            ):
                mascara = None
            self._desenhar_caixa_pil(img_pagina, coord, structured_mask=mascara, espaco=espaco)

    def scan_and_save(self, file_path: str, db: Session, user_team_id: int,
                      nome_original: str = None, nivel_seguranca: int = 1,
                      dir_original: Path = None, dir_censurado: Path = None,
                      niveis: dict | None = None, documento: "Documento" = None,
                      ignorar: set | None = None, trechos_extras: list | None = None) -> dict:
        """Escaneia e persiste, garantindo que o Documento nao fique pendurado.

        Um PDF corrompido, um tesseract ausente ou um erro de OCR no meio do
        processamento levantavam excecao DEPOIS do `Documento` ja gravado com
        `status_processamento='PROCESSANDO'`. A rota de upload respondia
        sucesso, o documento aparecia na lista para sempre sem PDF censurado e
        sem caminho — o pior estado possivel: visivel e inutilizavel.

        Aqui a excecao marca ERRO e segue; quem chama decide a resposta.

        `documento` (opcional) reusa um Documento ja criado (pela fila do
        upload em lote, que grava `AGUARDANDO` antes): o scan so o processa,
        sem criar linha nova, e o erro marca exatamente o doc deste arquivo.
        """
        try:
            return self._scan(file_path, db, user_team_id, nome_original,
                              nivel_seguranca, dir_original, dir_censurado, niveis,
                              documento=documento, ignorar=ignorar,
                              trechos_extras=trechos_extras)
        except Exception:
            if documento is not None:
                documento.status_processamento = "ERRO"
                db.flush()
                emitir_operacional("marcar_scan_erro", "erro", doc_id=documento.doc_id)
            else:
                self._marcar_erro(db, user_team_id, nome_original or file_path)
            raise

    def _marcar_erro(self, db: Session, user_team_id: int, doc_name: str):
        """Marca o ultimo Documento do usuario como ERRO, se ele existir.

        `commit=False`: quem chamou esta numa transacao que ainda vai tratar o
        erro; commitar aqui esconderia a falha do chamador.
        """
        documento = (
            db.query(Documento)
            .filter(
                Documento.user_team_id == user_team_id,
                Documento.nome_original == doc_name,
                Documento.status_processamento == "PROCESSANDO",
            )
            .order_by(Documento.doc_id.desc())
            .first()
        )
        if documento:
            documento.status_processamento = "ERRO"
            db.flush()
            emitir_operacional("marcar_scan_erro", "erro", doc_id=documento.doc_id)

    def _scan(self, file_path: str, db: Session, user_team_id: int,
              nome_original: str = None, nivel_seguranca: int = 1,
              dir_original: Path = None, dir_censurado: Path = None,
              niveis: dict | None = None, documento: "Documento" = None,
              ignorar: set | None = None, trechos_extras: list | None = None) -> dict:
        # Politica da equipe de destino (tipo -> nivel exigido); tipo ausente
        # fica com o nivel padrao de configuracoes_regex() ou do mapa do NER.
        niveis = niveis or {}
        # Revisao das tarjas: ids desmarcados e textos acrescentados (MANUAL).
        ignorar = set(ignorar or ())
        trechos_extras = [t for t in (trechos_extras or []) if t]
        ignorados = 0
        trechos_achados = set()
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Arquivo não encontrado: {file_path}")

        doc_name = nome_original or os.path.basename(file_path)
        nome_sem_extensao, extensao = os.path.splitext(doc_name)
        tamanho = os.path.getsize(file_path)

        with open(file_path, "rb") as f:
            file_hash = hashlib.sha256(f.read()).hexdigest()

        chave_base = f"{file_hash}:{user_team_id}:{__import__('datetime').datetime.utcnow().isoformat()}"
        chave_cripto = hashlib.sha256(chave_base.encode()).hexdigest()

        # A fila do lote cria o Documento (AGUARDANDO) antes de dispensar a
        # requisicao HTTP: o scan processa o registro existente em vez de
        # criar outro, para o doc_id que a API devolveu nao mudar.
        if documento is not None:
            novo_doc = documento
        else:
            novo_doc = Documento(
                user_team_id=user_team_id,
                nome_original=doc_name,
                extensao=extensao.replace('.', ''),
                tamanho_bytes=tamanho,
                nivel_seguranca=nivel_seguranca,
                chave_criptografica=chave_cripto,
                hash_documento=file_hash,
                caminho_storage="",
                status_processamento="PROCESSANDO",
                cpf_censurados=0,
            )
            db.add(novo_doc)
            db.flush()

        emitir_operacional("iniciar_scan", doc_id=novo_doc.doc_id)
        sensitive_count = 0
        cpf_censored_count = 0
        paginas_para_pdf = []
        achados_gemini = achados_para_hash(file_hash)

        with pdfplumber.open(file_path) as pdf:
            for page_num, page in enumerate(pdf.pages):
                texto = page.extract_text()
                img_pagina = page.to_image(resolution=150)

                if not texto or len(texto.strip()) < 20 or page.images:
                    emitir_operacional("iniciar_ocr", doc_id=novo_doc.doc_id)
                leituras, _ = self._leituras_pagina(page, texto, img_pagina)
                hibrida = len(leituras) > 1
                achados_demo_pagina = achados_gemini if page_num == 0 else []
                if not any(t for t, _ in leituras):
                    if achados_demo_pagina:
                        raise NenhumaMascaraAplicavel("Alvo da amostra Gemini sem texto mapeável.")
                    paginas_para_pdf.append(img_pagina.original.convert("RGB"))
                    continue

                segredos_encontrados = []
                tarjas = []

                achados_pagina = self._achados_leituras(leituras, page_num, file_hash) + achados_demo_pagina
                for achado_id, tipo, segredo in achados_pagina:
                    # Desmarcado na revisao: nao e tarjado nem gravado, mas
                    # continua fora do texto enviado ao NER.
                    segredos_encontrados.append(segredo)
                    obrigatorio_demo = (achado_id, tipo, segredo) in achados_demo_pagina
                    if achado_id in ignorar and not obrigatorio_demo:
                        ignorados += 1
                        continue
                    nivel = (MAPA_ENTIDADES_NER[tipo][0] if obrigatorio_demo
                             else self.regex_config[tipo]['level'])
                    count, coords = self._salvar_achado(
                        db, novo_doc.doc_id, page, page_num,
                        segredo, tipo, niveis.get(tipo, nivel), leituras, img_pagina,
                    )
                    sensitive_count += count
                    cpf_censored_count = increment_cpf_count(
                        cpf_censored_count,
                        tipo,
                        count,
                    )

                    structured_mask = (
                        mask_cpf(segredo)
                        if tipo == "CPF"
                        else mask_phone(segredo)
                        if tipo == "TELEFONE"
                        else mask_email(segredo)
                        if tipo == "EMAIL"
                        else None
                    )
                    # Em duas fontes, uma máscara que repinta caracteres
                    # reais pode sobrepor outra região protegida. Use opacidade.
                    if hibrida and structured_mask and any(c.isalnum() for c in structured_mask):
                        structured_mask = None
                    tarjas.extend((c, espaco, structured_mask, achado_id) for c, espaco in coords)

                # Trechos acrescentados na revisao: cobertos onde aparecerem,
                # com o nivel mais alto da politica (so o lider ve na parcial).
                for trecho in trechos_extras:
                    count, coords = self._salvar_achado(
                        db, novo_doc.doc_id, page, page_num,
                        trecho, TIPO_MANUAL, niveis.get(TIPO_MANUAL, NIVEL_MANUAL), leituras, img_pagina,
                    )
                    if not count:
                        continue
                    trechos_achados.add(trecho)
                    segredos_encontrados.append(trecho)
                    sensitive_count += count
                    tarjas.extend((c, espaco, None, ("manual", trecho)) for c, espaco in coords)

                # NER percorre cada leitura. Achados de uma fonte também
                # são mapeados nas ocorrências exatas na outra fonte.
                # Cada leitura deve classificar de forma independente. Quando
                # discordarem, preserve ambas as políticas para que a parcial
                # continue protegendo o dado pelo nível mais restritivo.
                segredos_base = list(segredos_encontrados)
                valores_base = {" ".join(v.split()) for v in segredos_base}
                ner_vistos = set()
                for texto, _ in leituras:
                    for tipo_banco, nivel, palavra_exata in self._achados_ner(texto, segredos_base):
                        valor = " ".join(palavra_exata.split())
                        chave = (tipo_banco, valor)
                        if valor in valores_base or chave in ner_vistos:
                            continue
                        ner_vistos.add(chave)
                        nivel = niveis.get(tipo_banco, nivel)
                        count, coords = self._salvar_achado(
                            db, novo_doc.doc_id, page, page_num,
                            palavra_exata, tipo_banco, nivel, leituras, img_pagina,
                        )
                        sensitive_count += count
                        segredos_encontrados.append(palavra_exata)
                        tarjas.extend(
                            (c, espaco, EMAIL_MASK if tipo_banco == "EMAIL" else None,
                             ("ner", tipo_banco, palavra_exata))
                            for c, espaco in coords
                        )

                self._desenhar_tarjas_pagina(img_pagina, tarjas)
                # Salvar original do raster, já pintado, nunca annotated.
                paginas_para_pdf.append(img_pagina.original.convert("RGB"))

        emitir_operacional("concluir_deteccao", doc_id=novo_doc.doc_id)

        if paginas_para_pdf and dir_censurado:
            dir_censurado.mkdir(parents=True, exist_ok=True)
            nome_tarjado = f"{file_hash}_tarjado.pdf"
            caminho_tarjado = dir_censurado / nome_tarjado

            for img in paginas_para_pdf:
                img.info = {}

            paginas_para_pdf[0].save(
                str(caminho_tarjado),
                format="PDF",
                save_all=True,
                append_images=paginas_para_pdf[1:]
            )

            emitir_operacional("gerar_pdf_tarjado", doc_id=novo_doc.doc_id)

            novo_doc.caminho_storage = str(caminho_tarjado)
            novo_doc.status_processamento = "CONCLUIDO"
        else:
            novo_doc.status_processamento = "ERRO"
            emitir_operacional("gerar_pdf_tarjado", "erro", doc_id=novo_doc.doc_id)

        novo_doc.cpf_censurados = cpf_censored_count

        return {
            "doc_id": novo_doc.doc_id,
            "hash": file_hash,
            "caminho_censurado": novo_doc.caminho_storage,
            "total_sensiveis": sensitive_count,
            "cpf_censurados": cpf_censored_count,
            "status": novo_doc.status_processamento,
            "ignorados": ignorados,
            "trechos_nao_encontrados": len(set(trechos_extras) - trechos_achados),
        }

    def _achados_ner(self, texto, segredos_encontrados):
        if not self.ia:
            return
        texto_limpo = texto
        for segredo in segredos_encontrados:
            texto_limpo = texto_limpo.replace(segredo, " " * len(segredo))
        pedacos_texto = []
        pedaco_atual = ""
        for linha in texto_limpo.split("\n"):
            if len(pedaco_atual) + len(linha) > 1000:
                pedacos_texto.append(pedaco_atual)
                pedaco_atual = linha + "\n"
            else:
                pedaco_atual += linha + "\n"
        if pedaco_atual:
            pedacos_texto.append(pedaco_atual)
        for pedaco in pedacos_texto:
            for ent in self.ia(pedaco):
                tipo_ia = ent["entity_group"]
                inicio, fim = ent["start"], ent["end"]
                while inicio > 0 and pedaco[inicio - 1] not in " \n\t([{":
                    inicio -= 1
                while fim < len(pedaco) and pedaco[fim] not in " \n\t)]}.,;:!?":
                    fim += 1
                palavra_exata = pedaco[inicio:fim].strip().strip(".,;:!?()[]")
                if tipo_ia in MAPA_ENTIDADES_NER and len(palavra_exata) > 2:
                    nivel, tipo_banco = MAPA_ENTIDADES_NER[tipo_ia]
                    yield tipo_banco, nivel, palavra_exata

    def _achados_da_pagina(self, texto: str, page_num: int) -> list[tuple[str, str, str]]:
        """Dados achados pelos padroes numa pagina, na ordem de deteccao.

        Cada item: (id, tipo, valor). O id (`p<pagina>-<tipo>-<n>`) e estavel
        para o mesmo arquivo e a mesma configuracao: a revisao das tarjas
        devolve os ids desmarcados, e o upload refaz a deteccao e pula esses.
        Valor repetido na pagina vira um achado so, como antes.
        """
        achados = []
        vistos = []
        contagem = {}
        for tipo, config in self.regex_config.items():
            for match in re.finditer(config['pattern'], texto):
                segredo = valor_detectado(match)
                # CPF, CNPJ, CNH, cartao e data: o formato bateu, mas so e dado
                # pessoal se a validacao conferir (evita tarjar numeros de
                # exemplo, sequencias repetidas e outros codigos).
                validador = VALIDADORES.get(tipo)
                if validador is not None and not validador(segredo):
                    emitir_operacional("descartar_achado_invalido", "negado")
                    continue
                if segredo in vistos:
                    continue
                vistos.append(segredo)
                contagem[tipo] = contagem.get(tipo, 0) + 1
                achados.append((f"p{page_num}-{tipo}-{contagem[tipo]}", tipo, segredo))
        return achados

    @staticmethod
    def _contar_ocorrencias(page, valor: str, usando_ocr: bool, ocr_data) -> int:
        """Quantas vezes o valor aparece na pagina, sem gravar nada."""
        if usando_ocr:
            return len(_ocorrencias_ocr(valor, ocr_data))
        return len(page.search(re.escape(valor)))

    @staticmethod
    def _achados_sobrepostos(texto, achados):
        """Identifica achados que compartilham caracteres, sem alterar IDs."""
        intervalos = sorted(
            (m.start(), m.end(), achado_id)
            for achado_id, _, valor in achados
            for m in re.finditer(re.escape(valor), texto)
        )
        ativos = []
        sobrepostos = set()
        for inicio, fim, achado_id in intervalos:
            ativos = [(outro_fim, outro_id) for outro_fim, outro_id in ativos if outro_fim > inicio]
            for _, outro_id in ativos:
                if outro_id != achado_id:
                    sobrepostos.update((achado_id, outro_id))
            ativos.append((fim, achado_id))
        return sobrepostos

    def detectar_achados(self, file_path: str) -> list[dict]:
        """O que o upload tarjaria, sem gravar nada (revisao das tarjas).

        Mesmo caminho do scan (texto ou OCR, padroes e validacoes), sem banco
        e sem arquivo de saida. Devolve o valor achado: quem chama decide como
        mostrar (a rota mascara antes de responder).
        """
        achados = []
        achados_gemini = achados_para_arquivo(file_path)
        file_hash = None
        with pdfplumber.open(file_path) as pdf:
            for page_num, page in enumerate(pdf.pages):
                texto = page.extract_text()
                leituras, raster = self._leituras_pagina(page, texto)
                hibrida = len(leituras) > 1
                achados_demo_pagina = achados_gemini if page_num == 0 else []
                if not any(t for t, _ in leituras):
                    if achados_demo_pagina:
                        raise NenhumaMascaraAplicavel("Alvo da amostra Gemini sem texto mapeável.")
                    continue
                if hibrida and file_hash is None:
                    with open(file_path, "rb") as origem:
                        file_hash = hashlib.file_digest(origem, "sha256").hexdigest()
                achados_pagina = self._achados_leituras(leituras, page_num, file_hash) + achados_demo_pagina
                sobrepostos = set().union(*(
                    self._achados_sobrepostos(t, achados_pagina) for t, _ in leituras
                ))
                for achado_id, tipo, valor in achados_pagina:
                    if hibrida:
                        ocorrencias, _ = self._mapear_hibrido(page, raster, valor, leituras)
                    else:
                        texto, dados = leituras[0]
                        ocorrencias = self._contar_ocorrencias(page, valor, dados is not None, dados)
                        if ocorrencias != _contagem_texto(texto, valor):
                            raise NenhumaMascaraAplicavel("Nao foi possivel mapear todas as ocorrencias.")
                    if not ocorrencias:
                        raise NenhumaMascaraAplicavel("Nao foi possivel mapear todas as ocorrencias.")
                    if ocorrencias:
                        achados.append({
                            "id": achado_id,
                            "tipo": tipo,
                            "pagina": page_num + 1,
                            "valor": valor,
                            "ocorrencias": ocorrencias,
                            "sobreposto": hibrida or achado_id in sobrepostos,
                            "obrigatorio": (achado_id, tipo, valor) in achados_demo_pagina,
                        })
        return achados

    def gerar_pdf_parcial(self, file_path: str, itens_para_cobrir: dict,
                          dir_destino: Path, nome_saida: str) -> Path:
        """Regera um PDF a partir do original, tapando so o que deve ficar tapado.

        itens_para_cobrir: dict {numero_pagina: [(coordenadas, espaco)]}. O
        espaco vem de `DadoSensivel.espaco_coordenadas`: sem ele, as caixas de
        uma pagina escaneada (pixels) eram reprojetadas como pontos do PDF e a
        tarja saia deslocada — o dado ficava visivel e outra area era coberta.
        Aceita tambem a coordenada "solta", assumindo `pdf`, que e o espaco de
        tudo que foi gravado antes desta coluna existir.
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Arquivo nao encontrado: {file_path}")

        total_caixas = sum(len(v) for v in itens_para_cobrir.values())

        paginas_para_pdf = []
        aplicadas = 0
        with pdfplumber.open(file_path) as pdf:
            for page_num, page in enumerate(pdf.pages):
                img_pagina = page.to_image(resolution=150)
                limites = _limites_pagina(page)

                tarjas = []
                for item in itens_para_cobrir.get(page_num, []):
                    tipo = None
                    if isinstance(item, list | tuple) and len(item) == 3 and isinstance(item[1], str):
                        coord, espaco = _desempacotar_caixa(item[:2])
                        tipo = item[2]
                    else:
                        coord, espaco = _desempacotar_caixa(item)
                    if _caixa_visivel(coord, espaco, limites, img_pagina.original.size) is None:
                        raise NenhumaMascaraAplicavel("Caixa invalida na descensura parcial.")
                    tarjas.append((coord, espaco, EMAIL_MASK if tipo == "EMAIL" else None, aplicadas))
                    aplicadas += 1

                self._desenhar_tarjas_pagina(img_pagina, tarjas)
                paginas_para_pdf.append(img_pagina.original.convert("RGB"))

        if not paginas_para_pdf:
            raise ValueError("Nenhuma pagina disponivel para gerar o PDF parcial.")

        # Toda caixa precisa corresponder a uma pagina e ter sido desenhada.
        if aplicadas != total_caixas:
            raise NenhumaMascaraAplicavel(
                f"{total_caixas} caixa(s) solicitada(s), {aplicadas} aplicadas."
            )

        dir_destino.mkdir(parents=True, exist_ok=True)
        caminho_parcial = dir_destino / nome_saida

        for img in paginas_para_pdf:
            img.info = {}

        paginas_para_pdf[0].save(
            str(caminho_parcial),
            format="PDF",
            save_all=True,
            append_images=paginas_para_pdf[1:]
        )
        emitir_operacional("gerar_pdf_parcial")
        return caminho_parcial
