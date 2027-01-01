"""Automatic discovery of playbooks: a search over playbook files, scored against the twins."""

from .genome import SEED_PLAYBOOK, canonical, crossover, mutate, validate
from .proposers import ModelProposer, MutationProposer
from .search import Arena, Scored, SearchResult, search

__all__ = ["SEED_PLAYBOOK", "canonical", "crossover", "mutate", "validate", "ModelProposer", "MutationProposer",
           "Arena", "Scored", "SearchResult", "search"]
