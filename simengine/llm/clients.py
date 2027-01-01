"""Model clients. Each one answers a list of requests with a list of answers.

- `MockClient` is a stand-in model: it reads the situation back out of the
  prompt text, lets a scripted persona decide, and writes the answer as a model
  would (prose, a code fence, sometimes broken JSON). It exists to exercise the
  whole prompt, parse, repair and store path for free. Its answers are not
  findings.
- `AnthropicClient` calls Claude through the official `anthropic` SDK, one
  call at a time or as a batch (half price, usually back within an hour).
- `OpenAICompatClient` calls any provider with an OpenAI-style chat endpoint
  (OpenRouter, OpenAI, xAI) with the standard library only.

No key is ever read from a file or written anywhere by this module. The SDK
and the HTTP client take credentials from the environment, or from a network
proxy that injects them.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ..decisions import Decision
from ..rng import draw_bool
from .pricing import cost_nano, price_of
from .prompts import obs_from_prompt


@dataclass
class Request:
    key: str
    system: str
    user: str
    kind: str
    meta: dict = field(default_factory=dict)     # used by the stand-in only; never sent to a provider


@dataclass
class Answer:
    text: str
    served_by: str = ""
    stop: str = "end"            # end | refusal | max_tokens | error:<what>
    tokens_in: int = 0
    tokens_out: int = 0
    cost_nano: int | None = 0


def _est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


# ---------------------------------------------------------------------------------------------
class MockClient:
    provider = "stand-in"

    def __init__(self, personas=None, malformed_ppm: int = 0, seed: int = 7, model: str = "stand-in"):
        from ..actors.scripted import PERSONAS
        self.personas = personas or PERSONAS
        self.malformed_ppm = malformed_ppm
        self.seed = seed
        self.model = model
        self.batch = False
        self.calls = 0

    def params(self) -> str:
        return f"malformed={self.malformed_ppm}"

    def price(self):
        return (0, 0)

    def complete_many(self, requests, store=None):
        from ..actors.scripted import scripted_move
        out = []
        for r in requests:
            self.calls += 1
            m = r.meta
            obs = obs_from_prompt(r.user)
            d = Decision(r.kind, obs, m.get("hid", 0), m.get("day", 0), m.get("step", 0),
                         m.get("sample", "s0"), m.get("persona", "calc"), m.get("seed", 0))
            mv = scripted_move(d, persona=self.personas[d.persona])
            raw = {"action": mv.action, "reason": mv.reason}
            if mv.target:
                raw["seller"] = mv.target
            if mv.cell:
                raw["cell"] = mv.cell
            if mv.flags:
                raw["flags"] = list(mv.flags)
            if mv.save_default:
                raw["save_default"] = True
            if mv.compare:
                raw["compare"] = True
            if mv.topic:
                raw["topic"] = mv.topic
            if mv.price:
                raw["price"] = mv.price
            if mv.wait_days:
                raw["wait_days"] = mv.wait_days
            body = json.dumps(raw, sort_keys=True)
            first_try = "could not be used" not in r.user
            if first_try and draw_bool(self.seed, self.malformed_ppm, "bad", r.key):
                text = "Let me think about what is best for my owner. I would go with " + body[:-1]
            else:
                text = "Here is my decision.\n```json\n" + body + "\n```"
            out.append(Answer(text, self.model, "end", _est_tokens(r.system + r.user), _est_tokens(text), 0))
        return out


# ---------------------------------------------------------------------------------------------
class AnthropicClient:
    """Claude through the official SDK.

    Written from the SDK reference. It has not been run from the build
    environment, which cannot reach the Anthropic API: run
    `python -m simengine check-model anthropic:<model>` once before a paid run.

    Thinking is always on for the current Opus and Sonnet models, so
    `max_tokens` must leave room for it. Depth is set with `effort`.

    In direct mode the request opts into the provider's refusal fallback, and
    the model that actually answered is recorded as `served_by`, so an answer
    given by another model can be told apart and left out of per-model
    results. Batches do not accept the fallback parameter.
    """
    provider = "anthropic"

    def __init__(self, model: str = "claude-opus-5-6", effort: str = "medium", max_tokens: int = 4096,
                 batch: bool = False, workers: int = 8, poll_seconds: int = 60, fallbacks: bool = True,
                 price_in=None, price_out=None):
        try:
            import anthropic
        except ImportError as e:                       # pragma: no cover - needs the optional package
            raise RuntimeError("install the optional package first: pip install 'simengine[anthropic]'") from e
        self._sdk = anthropic
        self._client = anthropic.Anthropic()
        self.model, self.effort, self.max_tokens = model, effort, max_tokens
        self.batch, self.workers, self.poll_seconds = batch, workers, poll_seconds
        self.fallbacks = fallbacks and not model.startswith("claude-haiku")
        self._price = price_of(model, price_in, price_out)

    def params(self) -> str:
        return f"effort={self.effort};max_tokens={self.max_tokens}"

    def price(self):
        return self._price

    def _kwargs(self, r: Request) -> dict:
        return dict(model=self.model, max_tokens=self.max_tokens, system=r.system,
                    messages=[{"role": "user", "content": r.user}],
                    output_config={"effort": self.effort})

    def _answer(self, msg) -> Answer:
        text = next((b.text for b in msg.content if b.type == "text"), "")
        stop = {"end_turn": "end", "refusal": "refusal", "max_tokens": "max_tokens"}.get(
            msg.stop_reason, str(msg.stop_reason))
        t_in, t_out = msg.usage.input_tokens, msg.usage.output_tokens
        return Answer(text, msg.model, stop, t_in, t_out,
                      cost_nano(self.model, t_in, t_out, batch=self.batch, price=self._price))

    def _one(self, r: Request) -> Answer:
        try:
            if self.fallbacks:
                msg = self._client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **self._kwargs(r))
            else:
                msg = self._client.messages.create(**self._kwargs(r))
        except self._sdk.APIError as e:
            return Answer("", "", f"error:{type(e).__name__}", 0, 0, 0)
        return self._answer(msg)

    def complete_many(self, requests, store=None):
        if not requests:
            return []
        if not self.batch:
            with ThreadPoolExecutor(max_workers=self.workers) as pool:
                return list(pool.map(self._one, requests))
        return self._batch(requests, store)

    def _batch(self, requests, store):
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request as BatchRequest
        by_id = {r.key[:40]: r for r in requests}
        answers = {}
        # a batch sent before a restart is read again here, so it is not paid for twice
        for batch_id, keys in (store.open_batches(self.provider, self.model) if store else []):
            if set(keys) & set(by_id):
                answers.update(self._read(batch_id))
                store.close_batch(batch_id)
        todo = [r for cid, r in by_id.items() if cid not in answers]
        if todo:
            batch = self._client.messages.batches.create(requests=[
                BatchRequest(custom_id=r.key[:40], params=MessageCreateParamsNonStreaming(**self._kwargs(r)))
                for r in todo])
            if store:
                store.note_batch(batch.id, self.provider, self.model, [r.key[:40] for r in todo])
            answers.update(self._read(batch.id))
            if store:
                store.close_batch(batch.id)
        return [answers.get(r.key[:40], Answer("", "", "error:missing", 0, 0, 0)) for r in requests]

    def _read(self, batch_id) -> dict:
        while True:
            batch = self._client.messages.batches.retrieve(batch_id)
            if batch.processing_status == "ended":
                break
            time.sleep(self.poll_seconds)
        out = {}
        for result in self._client.messages.batches.results(batch_id):
            if result.result.type == "succeeded":
                out[result.custom_id] = self._answer(result.result.message)
            else:
                out[result.custom_id] = Answer("", "", f"error:{result.result.type}", 0, 0, 0)
        return out


# ---------------------------------------------------------------------------------------------
ENDPOINTS = {
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "xai": ("https://api.x.ai/v1", "XAI_API_KEY"),
}


class OpenAICompatClient:
    """Any provider with an OpenAI-style `/chat/completions` endpoint, standard library only.

    The key is taken from the provider's usual environment variable. When the
    variable is not set, a placeholder is sent, which is what a network proxy
    that injects the real key expects.
    """

    def __init__(self, provider: str, model: str, max_tokens: int = 1024, workers: int = 8,
                 retries: int = 4, price_in=None, price_out=None, token_field: str = "max_tokens",
                 base_url: str | None = None, key_env: str | None = None, timeout: int = 120):
        base, env = ENDPOINTS.get(provider, (base_url, key_env))
        if not (base_url or base):
            raise ValueError(f"unknown provider {provider!r}: pass base_url")
        self.provider, self.model = provider, model
        self.url = (base_url or base).rstrip("/") + "/chat/completions"
        self.key_env = key_env or env or ""
        self.max_tokens, self.workers, self.retries = max_tokens, workers, retries
        self.token_field, self.timeout = token_field, timeout
        self._price = price_of(model, price_in, price_out)
        self.batch = False

    def params(self) -> str:
        return f"max_tokens={self.max_tokens}"

    def price(self):
        return self._price

    def post(self, body: dict):
        """Send one request body with retries. Returns (parsed answer, "") or (None, what went wrong)."""
        key = os.environ.get(self.key_env, "") or "placeholder-key-set-by-proxy"
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST", headers={
            "Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "simengine"})
        wait, last = 2, "unknown"
        for _ in range(self.retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode()), ""
            except urllib.error.HTTPError as e:
                last = f"http_{e.code}"
                if e.code not in (408, 409, 429) and e.code < 500:
                    return None, last
            except (urllib.error.URLError, TimeoutError, ValueError) as e:
                last = type(e).__name__
            time.sleep(wait)
            wait *= 2
        return None, last

    def usage(self, data: dict, prompt_chars: int, text: str):
        """(tokens in, tokens out, cost in nano-dollars) of one answer."""
        usage = data.get("usage") or {}
        t_in = int(usage.get("prompt_tokens") or max(1, prompt_chars // 4))
        t_out = int(usage.get("completion_tokens") or _est_tokens(text))
        cost = cost_nano(self.model, t_in, t_out, price=self._price)
        if usage.get("cost") is not None:               # OpenRouter reports the charge in dollars
            cost = int(round(float(usage["cost"]) * 1_000_000_000))
        return t_in, t_out, cost

    def _one(self, r: Request) -> Answer:
        body = {"model": self.model, self.token_field: self.max_tokens,
                "messages": [{"role": "system", "content": r.system}, {"role": "user", "content": r.user}]}
        data, err = self.post(body)
        if data is None:
            return Answer("", "", f"error:{err}", 0, 0, 0)
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError):
            return Answer("", "", "error:bad_response", 0, 0, 0)
        t_in, t_out, cost = self.usage(data, len(r.system + r.user), text)
        stop = {"stop": "end", "length": "max_tokens", "content_filter": "refusal"}.get(
            choice.get("finish_reason"), "end")
        return Answer(text, str(data.get("model") or self.model), stop, t_in, t_out, cost)

    def complete_many(self, requests, store=None):
        if not requests:
            return []
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            return list(pool.map(self._one, requests))


def make_client(spec: str, **kw):
    """`stand-in`, `anthropic:<model>`, `openrouter:<model>`, `openai:<model>` or `xai:<model>`."""
    if spec in ("stand-in", "mock"):
        return MockClient(**kw)
    provider, _, model = spec.partition(":")
    if not model:
        raise ValueError(f"model spec {spec!r} must look like provider:model")
    if provider == "anthropic":
        return AnthropicClient(model, **kw)
    return OpenAICompatClient(provider, model, **kw)
