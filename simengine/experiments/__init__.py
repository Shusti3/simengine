"""The experiments. Importing this package fills the registry."""

from .base import REGISTRY, GROUPS, Ctx, Outcome, Table, Chart, Check
from . import (checks, oneshot, relations, forks, patterns, causal, surrogate, calibration,  # noqa: F401
               discovery, rivals, sandbox)

__all__ = ["REGISTRY", "GROUPS", "Ctx", "Outcome", "Table", "Chart", "Check"]
