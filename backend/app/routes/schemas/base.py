from typing import Annotated

from app.bot_id import BOT_ID_PATTERN
from fastapi import Path
from humps import camelize
from pydantic import BaseModel


class BaseSchema(BaseModel):
    class Config:
        alias_generator = camelize
        populate_by_name = True


# Bot ID in the path of a request.
BotIdPath = Annotated[str, Path(pattern=BOT_ID_PATTERN)]
