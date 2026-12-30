from decimal import Decimal
from app.routes.schemas.base import BaseSchema
from app.repositories.models.common import Float


class BedrockGuardrailsInput(BaseSchema):
    is_guardrail_enabled: bool
    hate_threshold: int
    insults_threshold: int
    sexual_threshold: int
    violence_threshold: int
    misconduct_threshold: int
    grounding_threshold: Float
    relevance_threshold: Float
    # Ignored. The Guardrail is created and recorded on the bot by the embedding state machine.
    # Kept for compatibility with clients that send the values read from the bot.
    guardrail_arn: str = ""
    guardrail_version: str = ""


class BedrockGuardrailsOutput(BaseSchema):
    is_guardrail_enabled: bool
    hate_threshold: int
    insults_threshold: int
    sexual_threshold: int
    violence_threshold: int
    misconduct_threshold: int
    grounding_threshold: Float
    relevance_threshold: Float
    guardrail_arn: str
    guardrail_version: str
