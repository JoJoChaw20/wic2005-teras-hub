"""One monotonic deadline for protected C4 device work."""

from contextlib import contextmanager
from contextvars import ContextVar
import time


operation_end = ContextVar("c4_operation_end", default=None)


@contextmanager
def bounded(end):
    token = operation_end.set(end)
    try:
        yield
    finally:
        operation_end.reset(token)


def remaining(limit, *, reserve=0.25):
    end = operation_end.get()
    if end is None:
        return limit
    seconds = min(limit, (end - time.monotonic_ns()) / 1e9 - reserve)
    if seconds <= 0:
        raise TimeoutError("protected operation deadline exhausted")
    return seconds
