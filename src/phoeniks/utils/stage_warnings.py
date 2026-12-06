"""The warnings phoeniks gives while it computes a result travel with the result.

Each function of the pipeline that returns a THzData is decorated with stage. The warnings given
while it runs (phoeniks._warn.warn) are kept, and the THzData it returns carries them after the
ones of the THzData it was given. A result saved with save_result writes them into the run's
log.txt, so a warning that qualifies a number, a band narrowed to a known material or a delay
the layers cannot explain, is written next to it, whether or not the script's logging showed it.

A stage that another stage calls adds nothing of its own: the outermost one keeps every warning
once. Each call keeps its own, also when stages run in several threads at once.
"""
import functools

from .._warn import KEPT
from ..types import THzData


def stage(function=None, *, name: str | None = None):
    """function, with the warnings phoeniks gives while it runs kept on the THzData it returns,
    each line headed by the stage's name: name, else the function's."""
    if function is None:
        return functools.partial(stage, name=name)
    heading = name or function.__name__

    @functools.wraps(function)
    def wrapped(*args, **kwargs):
        if KEPT.get() is not None:
            return function(*args, **kwargs)
        kept: list[str] = []
        token = KEPT.set(kept)
        try:
            result = function(*args, **kwargs)
        finally:
            KEPT.reset(token)
        if isinstance(result, THzData):
            given = next((value for value in (*args, *kwargs.values()) if isinstance(value, THzData)),
                         None)
            earlier = list(given.warnings) if given is not None else []
            result.warnings = earlier + [f"{heading}: {line}" for line in kept]
        return result
    return wrapped
