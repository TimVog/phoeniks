"""phoeniks's warnings: logged, and kept for the result they qualify.

warn() logs a warning as logger.warning() does, and also keeps it for the result being computed,
whatever the script's logging lets through: a script may quiet phoeniks's console output, the
result's log.txt still holds what qualifies its numbers. Which result is being computed is a
context variable, so stages running at the same time in several threads keep their own.

Imports nothing from phoeniks, so every module can use it.
"""
import contextvars
import logging

# The warnings of the result being computed, None outside a stage (see utils.stage_warnings)
KEPT: contextvars.ContextVar[list[str] | None] = contextvars.ContextVar("phoeniks_kept_warnings",
                                                                         default=None)


def warn(logger: logging.Logger, message: str) -> None:
    """Log message as a warning and keep it for the result being computed."""
    logger.warning(message)
    kept = KEPT.get()
    if kept is not None:
        kept.append(message)
