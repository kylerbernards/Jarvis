"""Canvas feed for the interface (read-only, token-protected).

  GET /canvas/api/upcoming   assignments due in the next 7 days + current grades   [token]
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from fastapi import APIRouter, Depends

from .canvas import Canvas, CanvasError


def build_canvas_router(canvas: Canvas, require_token: Callable) -> APIRouter:
    router = APIRouter()

    @router.get("/canvas/api/upcoming", dependencies=[Depends(require_token)])
    async def upcoming(days: int = 7) -> dict:
        if not canvas.configured:
            return {"connected": False}
        try:
            items = await asyncio.to_thread(canvas.upcoming, days)
            grades = await asyncio.to_thread(canvas.grades)
        except CanvasError as exc:
            return {"connected": True, "error": str(exc)}
        return {"connected": True, "upcoming": items, "grades": grades}

    return router
