"""Module runtime lifecycle repository: durable state without auto-activation."""
from .repository import (
    ModuleLifecycleError,
    init_runtime_store,
    try_init_runtime_store,
    prepare_runtime,
    module_runtime_state,
    transition_runtime,
    discard_disabled_runtime,
)

__all__ = (
    "ModuleLifecycleError", "init_runtime_store", "try_init_runtime_store",
    "prepare_runtime", "module_runtime_state", "transition_runtime",
    "discard_disabled_runtime",
)
