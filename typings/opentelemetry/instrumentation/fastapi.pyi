from typing import Any

from fastapi import FastAPI

class FastAPIInstrumentor:
    @staticmethod
    def instrument_app(
        app: FastAPI,
        *,
        excluded_urls: str | None = ...,
        **kwargs: Any,
    ) -> None: ...
