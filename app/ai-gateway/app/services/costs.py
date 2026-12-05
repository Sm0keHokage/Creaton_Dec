from decimal import Decimal
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repositories import ModelPricingRepository


async def estimate_cost_usd(
    session: AsyncSession,
    *,
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> Optional[Decimal]:
    pricing = await ModelPricingRepository.get_active(session, provider, model)
    if not pricing:
        return None

    input_cost = (Decimal(prompt_tokens) / Decimal(1000)) * pricing.input_per_1k_usd
    output_cost = (Decimal(completion_tokens) / Decimal(1000)) * pricing.output_per_1k_usd
    return (input_cost + output_cost).quantize(Decimal("0.00000001"))
