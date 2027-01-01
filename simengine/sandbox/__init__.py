"""The sandbox: a mock store and inbox that an agent has to use through tools.

    world.py    one decision as a store or an inbox: the tools, the trace, the move
    agents.py   a rule-based browser, a model that drives the tools, and the backend for the engine
    chat.py     a conversation with tools for Claude, for OpenAI-style services, and a free stand-in
    http.py     the same world over local HTTP, for an agent stack that is not written in Python
"""

from .agents import Browser, SandboxBackend, ToolAgent, first_message, system_prompt
from .chat import Turn, open_chat
from .world import SHAPED_AFTER, Session, Tool, calls_for, candidate_of, product_doc

__all__ = ["Browser", "SandboxBackend", "ToolAgent", "first_message", "system_prompt", "Turn", "open_chat",
           "SHAPED_AFTER", "Session", "Tool", "calls_for", "candidate_of", "product_doc"]
