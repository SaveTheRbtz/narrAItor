"""Async narration generation and delivery state for Skyrim polling."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from narraitor.agent.models import NarrationRequest, NarrationResponse
from narraitor.skyrim.models import NarrationDeliveryStatus

LOGGER = logging.getLogger(__name__)

type NarrationGenerator = Callable[[NarrationRequest], Awaitable[NarrationResponse]]
type NarrationFailureHandler = Callable[[str], Awaitable[None]]
type NarrationStartedHandler = Callable[[NarrationResponse], Awaitable[None]]


class SkyrimNarrationCoordinator:
    """Run expensive narration work in the background and hold results until delivery."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._ready: dict[str, NarrationResponse] = {}

    async def ready_response(self, session_id: str) -> NarrationResponse | None:
        """Return the generated response waiting for Skyrim to acknowledge playback."""
        async with self._lock:
            return self._ready.get(session_id)

    async def is_generating(self, session_id: str) -> bool:
        """Return whether a narration run is currently being generated."""
        async with self._lock:
            task = self._tasks.get(session_id)
            return task is not None and not task.done()

    async def start_generation(
        self,
        request: NarrationRequest,
        *,
        generate: NarrationGenerator,
        fail_response: NarrationFailureHandler,
    ) -> bool:
        """Start a background generation task if this session is not already busy."""
        async with self._lock:
            if request.session_id in self._ready or request.session_id in self._tasks:
                return False
            self._tasks[request.session_id] = asyncio.create_task(
                self._generate(request, generate=generate, fail_response=fail_response),
                name=f"skyrim-narration-{request.session_id}",
            )
        return True

    async def acknowledge(
        self,
        *,
        session_id: str,
        run_id: str,
        status: NarrationDeliveryStatus,
        started: NarrationStartedHandler,
        failed: NarrationFailureHandler,
    ) -> bool:
        """Apply Skyrim delivery feedback to the pending generated response."""
        async with self._lock:
            response = self._ready.get(session_id)
            if response is None or response.run_id != run_id:
                return False
            del self._ready[session_id]

        if status == "started":
            await started(response)
        else:
            await failed(session_id)
        return True

    async def close(self) -> None:
        """Cancel any background generation still running."""
        async with self._lock:
            tasks = list(self._tasks.values())
            self._tasks.clear()
            self._ready.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _generate(
        self,
        request: NarrationRequest,
        *,
        generate: NarrationGenerator,
        fail_response: NarrationFailureHandler,
    ) -> None:
        try:
            response = await generate(request)
        except Exception:
            await fail_response(request.session_id)
            LOGGER.exception(
                "skyrim background narration failed session_id=%s event_count=%s",
                request.session_id,
                len(request.events),
            )
        else:
            async with self._lock:
                self._ready[request.session_id] = response
            LOGGER.info(
                "skyrim background narration ready "
                "run_id=%s session_id=%s event_count=%s voiceover_duration_ms=%s",
                response.run_id,
                request.session_id,
                len(request.events),
                response.voiceover.duration_ms,
            )
        finally:
            async with self._lock:
                self._tasks.pop(request.session_id, None)
