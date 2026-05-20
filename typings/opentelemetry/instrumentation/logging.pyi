from typing import Any

class LoggingInstrumentor:
    def instrument(
        self,
        *,
        set_logging_format: bool = ...,
        logging_format: str = ...,
        log_level: int = ...,
        enable_log_auto_instrumentation: bool = ...,
        **kwargs: Any,
    ) -> None: ...
