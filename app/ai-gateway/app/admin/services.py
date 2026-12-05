from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from sqlalchemy import func, select, and_, Integer
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.models import RequestLog


class AnalyticsService:

    @staticmethod
    async def get_dashboard_stats(
        session: AsyncSession,
        days: int = 7
    ) -> Dict:
        """Общая статистика за последние N дней"""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        # Общие цифры
        total_query = select(
            func.count(RequestLog.id).label("total_requests"),
            func.sum(RequestLog.prompt_tokens).label("total_prompt_tokens"),
            func.sum(RequestLog.completion_tokens).label("total_completion_tokens"),
            func.sum(RequestLog.total_tokens).label("total_tokens"),
            func.avg(RequestLog.latency_ms).label("avg_latency"),
            func.sum(
                func.cast(RequestLog.success == False, Integer)
            ).label("failed_requests"),
        ).where(RequestLog.created_at >= since)

        result = await session.execute(total_query)
        row = result.one()

        # По провайдерам
        by_provider_query = select(
            RequestLog.provider,
            func.count(RequestLog.id).label("requests"),
            func.sum(RequestLog.prompt_tokens).label("prompt_tokens"),
            func.sum(RequestLog.completion_tokens).label("completion_tokens"),
            func.sum(RequestLog.total_tokens).label("tokens"),
            func.avg(RequestLog.latency_ms).label("avg_latency"),
        ).where(
            RequestLog.created_at >= since
        ).group_by(RequestLog.provider)

        providers_result = await session.execute(by_provider_query)
        by_provider = [
            {
                "provider": r.provider,
                "requests": r.requests,
                "prompt_tokens": r.prompt_tokens or 0,
                "completion_tokens": r.completion_tokens or 0,
                "tokens": r.tokens or 0,
                "avg_latency": round(r.avg_latency or 0),
            }
            for r in providers_result.all()
        ]

        # По источникам
        by_source_query = select(
            RequestLog.source,
            func.count(RequestLog.id).label("requests"),
            func.sum(RequestLog.prompt_tokens).label("prompt_tokens"),
            func.sum(RequestLog.completion_tokens).label("completion_tokens"),
            func.sum(RequestLog.total_tokens).label("tokens"),
        ).where(
            and_(
                RequestLog.created_at >= since,
                RequestLog.source.isnot(None)
            )
        ).group_by(RequestLog.source).order_by(
            func.count(RequestLog.id).desc()
        ).limit(10)

        source_result = await session.execute(by_source_query)
        by_source = [
            {
                "source": r.source,
                "requests": r.requests,
                "prompt_tokens": r.prompt_tokens or 0,
                "completion_tokens": r.completion_tokens or 0,
                "tokens": r.tokens or 0,
            }
            for r in source_result.all()
        ]

        # График по дням
        daily_query = select(
            func.date_trunc("day", RequestLog.created_at).label("day"),
            func.count(RequestLog.id).label("requests"),
            func.sum(RequestLog.total_tokens).label("tokens"),
        ).where(
            RequestLog.created_at >= since
        ).group_by("day").order_by("day")

        daily_result = await session.execute(daily_query)
        daily = [
            {
                "day": r.day.strftime("%d.%m"),
                "requests": r.requests,
                "tokens": r.tokens or 0,
            }
            for r in daily_result.all()
        ]

        return {
            "total_requests": row.total_requests or 0,
            "total_prompt_tokens": row.total_prompt_tokens or 0,
            "total_completion_tokens": row.total_completion_tokens or 0,
            "total_tokens": row.total_tokens or 0,
            "avg_latency": round(row.avg_latency or 0),
            "failed_requests": row.failed_requests or 0,
            "by_provider": by_provider,
            "by_source": by_source,
            "daily": daily,
            "days": days,
        }

    @staticmethod
    async def get_prompt_stats(
        session: AsyncSession,
        prompt_id: str,
        days: int = 7,
    ) -> Dict:
        """Статистика по конкретному промпту"""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        query = select(
            func.count(RequestLog.id).label("total"),
            func.sum(RequestLog.total_tokens).label("tokens"),
            func.avg(RequestLog.latency_ms).label("avg_latency"),
            func.sum(
                func.cast(RequestLog.success == True, Integer)
            ).label("success_count"),
        ).where(
            and_(
                RequestLog.prompt_id == prompt_id,
                RequestLog.created_at >= since,
            )
        )
        result = await session.execute(query)
        row = result.one()

        # По моделям для этого промпта
        by_model_query = select(
            RequestLog.model,
            RequestLog.provider,
            func.count(RequestLog.id).label("requests"),
            func.sum(RequestLog.total_tokens).label("tokens"),
        ).where(
            and_(
                RequestLog.prompt_id == prompt_id,
                RequestLog.created_at >= since,
            )
        ).group_by(RequestLog.model, RequestLog.provider)

        model_result = await session.execute(by_model_query)

        return {
            "total": row.total or 0,
            "tokens": row.tokens or 0,
            "avg_latency": round(row.avg_latency or 0),
            "success_rate": (
                round(row.success_count / row.total * 100)
                if row.total else 0
            ),
            "by_model": [
                {
                    "model": r.model,
                    "provider": r.provider,
                    "requests": r.requests,
                    "tokens": r.tokens or 0,
                }
                for r in model_result.all()
            ],
        }

    @staticmethod
    async def get_recent_logs(
        session: AsyncSession,
        limit: int = 50,
        provider: Optional[str] = None,
        source: Optional[str] = None,
        success: Optional[bool] = None,
    ) -> List[Dict]:
        """Последние запросы с фильтрацией"""
        query = select(RequestLog).order_by(
            RequestLog.created_at.desc()
        ).limit(limit)

        conditions = []
        if provider:
            conditions.append(RequestLog.provider == provider)
        if source:
            conditions.append(RequestLog.source == source)
        if success is not None:
            conditions.append(RequestLog.success == success)

        if conditions:
            query = query.where(and_(*conditions))

        result = await session.execute(query)
        return [
            {
                "id": log.id,
                "source": log.source,
                "provider": log.provider,
                "model": log.model,
                "prompt_tokens": log.prompt_tokens,
                "completion_tokens": log.completion_tokens,
                "total_tokens": log.total_tokens,
                "latency_ms": log.latency_ms,
                "success": log.success,
                "error": log.error,
                "is_stream": log.is_stream,
                "request_id": log.request_id,
                "created_at": log.created_at.strftime("%d.%m %H:%M:%S"),
            }
            for log in result.scalars().all()
        ]