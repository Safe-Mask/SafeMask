from pydantic import BaseModel, Field


class PastaBaseUpdate(BaseModel):
    """Corpo de PUT /configuracao/pasta-base: caminho local da pasta."""

    caminho: str = Field(min_length=1, max_length=4096)
