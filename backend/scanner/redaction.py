from PIL import Image, ImageDraw, ImageFont

from scanner.patterns import EMAIL_MASK

CPF_MASK = "***.***.***-**"


def _fonte_que_cabe(drawer: ImageDraw.ImageDraw, mask: str, box_w: int, box_h: int):
    """Maior fonte default que deixa `mask` inteira dentro da caixa.

    Sem isto os asteriscos usavam a fonte bitmap fixa do PIL e sumiam numa
    caixa de 150 dpi: a regiao ficava so branca, sem mascara visivel.
    """
    fonte = ImageFont.load_default()
    tamanho = 1
    while tamanho <= 200:
        candidata = ImageFont.load_default(size=tamanho)
        bb = drawer.textbbox((0, 0), mask, font=candidata)
        if (bb[2] - bb[0]) > box_w or (bb[3] - bb[1]) > box_h:
            break
        fonte = candidata
        tamanho += 1
    return fonte


def draw_structured_mask(
    image: Image.Image,
    bounds: tuple[float, float, float, float],
    mask: str,
) -> None:
    left, top, right, bottom = (round(value) for value in bounds)
    drawer = ImageDraw.Draw(image)
    drawer.rectangle((left, top, right, bottom), fill="black")

    box_w = max(1, right - left)
    box_h = max(1, bottom - top)
    fonte = _fonte_que_cabe(drawer, mask, box_w, box_h)
    text_bounds = drawer.textbbox((0, 0), mask, font=fonte)
    text_width = text_bounds[2] - text_bounds[0]
    text_height = text_bounds[3] - text_bounds[1]
    text_left = left + max(2, (box_w - text_width) // 2)
    text_top = top + max(0, (box_h - text_height) // 2)
    drawer.text((text_left, text_top), mask, fill="white", font=fonte)


def draw_cpf_mask(image: Image.Image, bounds: tuple[float, float, float, float]) -> None:
    draw_structured_mask(image, bounds, CPF_MASK)


def draw_email_mask(image: Image.Image, bounds: tuple[float, float, float, float]) -> None:
    """Cobre a regiao por inteiro; escreve somente **@** se houver espaco.

    O marcador nunca ocupa pixels fora da caixa. Sem espaco legivel, deixa a
    tarja preta, evitando qualquer tentativa de preservar o texto original.
    """
    left, top, right, bottom = (round(value) for value in bounds)
    drawer = ImageDraw.Draw(image)
    drawer.rectangle((left, top, right, bottom), fill="black")
    largura, altura = right - left + 1, bottom - top + 1
    if largura < 15 or altura < 7:
        return
    fonte = _fonte_que_cabe(drawer, EMAIL_MASK, largura - 2, altura - 2)
    bb = drawer.textbbox((0, 0), EMAIL_MASK, font=fonte)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    if not (0 < tw <= largura - 2 and 0 < th <= altura - 2):
        return
    # Renderiza numa imagem separada para garantir o recorte exato.
    recorte = Image.new("RGB", (largura, altura), "black")
    d = ImageDraw.Draw(recorte)
    d.text(((largura - tw) // 2 - bb[0], (altura - th) // 2 - bb[1]),
           EMAIL_MASK, font=fonte, fill="white")
    image.paste(recorte, (left, top))
