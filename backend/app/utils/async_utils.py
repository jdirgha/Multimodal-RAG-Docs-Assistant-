"""Bridges for running blocking sync work (ML inference, network SDK calls)
without freezing the FastAPI event loop."""

from __future__ import annotations

import asyncio
import queue
from typing import Any, AsyncIterator, Callable, TypeVar

T = TypeVar("T")


async def iter_in_thread(
    gen_func: Callable[..., Any], *args: Any, **kwargs: Any
) -> AsyncIterator[Any]:
    """Run a blocking generator in a worker thread, yielding items as they arrive
    without blocking the event loop between items."""
    q: "queue.Queue[tuple[str, Any]]" = queue.Queue()
    loop = asyncio.get_event_loop()

    def worker() -> None:
        try:
            for item in gen_func(*args, **kwargs):
                q.put(("item", item))
        except Exception as e:  # noqa: BLE001
            q.put(("error", e))
        finally:
            q.put(("done", None))

    loop.run_in_executor(None, worker)
    while True:
        kind, payload = await loop.run_in_executor(None, q.get)
        if kind == "item":
            yield payload
        elif kind == "error":
            raise payload
        else:
            break
