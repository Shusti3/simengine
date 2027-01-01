"""The model path: prompts, parsing, the answer store, the spend cap and the clients."""

import json
import os
import sys
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from simengine.actors.seller import load_playbook
from simengine.decisions import normalize
from simengine.driver import ScriptedBackend, run_many
from simengine.engine import RunSpec
from simengine.experiments.harness import candidate, pick
from simengine.llm import (AnswerStore, MockClient, ModelBackend, OpenAICompatClient, PanelBackend, SpendCapReached,
                           extract_json, make_client, render)
from simengine.llm.clients import Answer, Request
from simengine.llm.prompts import obs_from_prompt
from simengine.world import make_household, make_market
from simengine.worldlib import load_world

SEED = 20270101


def specs(n=60, world="future_mandate"):
    out = []
    for i in range(n):
        mk = make_market(SEED, "whey_protein", i % 3)
        out.append(RunSpec(make_household(SEED, i, "whey_protein", sponsors=mk.sponsors), mk, load_world(world),
                           load_playbook("club_proactive_v1"), SEED))
    return out


def one_pick(hid=1):
    return pick([candidate("brand", "Larkmoor", 3325), candidate("rival_big", "Grand Meridian", 3500)],
                category="whey_protein", hid=hid, persona="calc", seed=SEED)


class Parsing(unittest.TestCase):
    def test_json_is_found_inside_prose_and_fences(self):
        self.assertEqual(extract_json('{"action": "drop"}'), {"action": "drop"})
        self.assertEqual(extract_json('Sure.\n```json\n{"action": "file", "flags": []}\n```\nDone.')["action"], "file")
        self.assertEqual(extract_json('I thought {about it}. {"action": "relay"}')["action"], "relay")
        self.assertIsNone(extract_json("no braces here"))
        self.assertIsNone(extract_json('{"action": "choose"'))
        self.assertIsNone(extract_json(""))

    def test_an_unusable_answer_becomes_the_safe_fallback(self):
        d = one_pick()
        self.assertFalse(normalize("pick", {"action": "buy everything"}, d.obs).valid)
        self.assertFalse(normalize("pick", {"action": "choose", "seller": "nobody"}, d.obs).valid)
        self.assertFalse(normalize("pick", ["choose"], d.obs).valid)
        self.assertEqual(normalize("pick", {"action": "buy"}, d.obs).action, "ask_owner")
        self.assertEqual(normalize("gatekeep", {"action": "explode"}, {}).action, "file")
        ok = normalize("pick", {"action": "choose", "seller": "brand", "cell": "list"}, d.obs)
        self.assertTrue(ok.valid)
        self.assertEqual((ok.target, ok.cell), ("brand", "list"))

    def test_the_prompt_holds_the_situation_and_reads_back(self):
        d = one_pick()
        system, user = render("pick", d.obs)
        self.assertIn("personal shopping agent", system)
        self.assertEqual(obs_from_prompt(user), d.obs)
        self.assertNotIn("persona", user)
        self.assertNotIn("wtp", user)


class StandInPath(unittest.TestCase):
    def test_the_model_path_gives_the_same_lives_as_the_scripted_path(self):
        ss = specs()
        a = run_many(ss, ScriptedBackend())
        b = run_many(ss, ModelBackend(MockClient(), AnswerStore()))
        self.assertEqual([r.digest for r in a], [r.digest for r in b])

    def test_a_replay_from_the_store_calls_no_model(self):
        ss, store = specs(), AnswerStore()
        first = ModelBackend(MockClient(), store)
        a = run_many(ss, first)

        class Dead(MockClient):
            def complete_many(self, requests, store=None):
                raise AssertionError("the model was called during a replay")

        second = ModelBackend(Dead(), store)
        b = run_many(ss, second)
        self.assertEqual([r.digest for r in a], [r.digest for r in b])
        self.assertEqual(second.stats["sent"], 0)
        self.assertEqual(second.stats["from_store"], second.stats["asked"])

    def test_broken_json_is_repaired_with_one_retry(self):
        ss = specs()
        a = run_many(ss, ScriptedBackend())
        back = ModelBackend(MockClient(malformed_ppm=300_000), AnswerStore())
        b = run_many(ss, back)
        self.assertGreater(back.stats["repaired"], 0)
        self.assertEqual(back.stats["invalid"], 0)
        self.assertEqual([r.digest for r in a], [r.digest for r in b])

    def test_without_repair_a_broken_answer_is_counted_and_falls_back(self):
        back = ModelBackend(MockClient(malformed_ppm=300_000), AnswerStore(), repair=False)
        res = run_many(specs(), back)
        self.assertGreater(back.stats["invalid"], 0)
        self.assertEqual(back.stats["invalid"], sum(r.counts["invalid_moves"] for r in res))

    def test_a_panel_routes_each_household_to_its_own_agent(self):
        a, b = ModelBackend(MockClient(), AnswerStore()), ModelBackend(MockClient(), AnswerStore())
        panel = PanelBackend({"calc": a, "social": b, "cautious": b})
        res = run_many(specs(), panel)
        self.assertGreater(a.stats["asked"], 0)
        self.assertGreater(b.stats["asked"], 0)
        self.assertEqual(a.stats["asked"] + b.stats["asked"], sum(r.counts["decisions"] for r in res))


class Priced(MockClient):
    """A stand-in with a price, so the cap can be tested."""

    def price(self):
        return (1000, 1000)

    def complete_many(self, requests, store=None):
        out = super().complete_many(requests, store)
        for a in out:
            a.cost_nano = (a.tokens_in + a.tokens_out) * 1000
        return out


class SpendCap(unittest.TestCase):
    def test_the_cap_stops_the_run_and_a_resume_never_pays_twice(self):
        decisions = [one_pick(i) for i in range(300)]
        store = AnswerStore()
        first = ModelBackend(Priced(), store, cap_nano=40_000_000, chunk=20)
        with self.assertRaises(SpendCapReached):
            first.decide(decisions)
        self.assertGreater(first.stats["sent"], 0)
        self.assertLess(first.stats["sent"], 300)
        self.assertLessEqual(store.spent_nano("stand-in"), 40_000_000)
        second = ModelBackend(Priced(), store, cap_nano=10_000_000_000, chunk=20)
        moves = second.decide(decisions)
        self.assertEqual(len(moves), 300)
        self.assertEqual(first.stats["sent"] + second.stats["sent"], 300)

    def test_a_cap_needs_a_known_price(self):
        class NoPrice(MockClient):
            def price(self):
                return None
        with self.assertRaises(ValueError):
            ModelBackend(NoPrice(), AnswerStore(), cap_nano=1)

    def test_a_failed_call_is_not_stored_and_is_asked_again(self):
        class Flaky(MockClient):
            fail = True

            def complete_many(self, requests, store=None):
                if Flaky.fail:
                    return [Answer("", "", "error:http_500") for _ in requests]
                return super().complete_many(requests, store)

        store = AnswerStore()
        back = ModelBackend(Flaky(), store)
        mv = back.decide([one_pick()])[0]
        self.assertFalse(mv.valid)
        self.assertEqual(store.count(), 0)
        Flaky.fail = False
        self.assertTrue(ModelBackend(Flaky(), store).decide([one_pick()])[0].valid)
        self.assertEqual(store.count(), 1)

    def test_a_refusal_is_counted_and_falls_back(self):
        class Refuses(MockClient):
            def complete_many(self, requests, store=None):
                return [Answer("", "stand-in", "refusal") for _ in requests]

        back = ModelBackend(Refuses(), AnswerStore())
        mv = back.decide([one_pick()])[0]
        self.assertEqual((mv.valid, mv.action, back.stats["refusals"]), (False, "ask_owner", 1))


class _Chat(BaseHTTPRequestHandler):
    calls, fail_first, seen = 0, 0, []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Chat.calls += 1
        _Chat.seen.append((self.path, self.headers.get("Authorization"), body))
        if _Chat.calls <= _Chat.fail_first:
            self.send_response(500)
            self.end_headers()
            return
        reply = {"model": "served-model", "choices": [{"finish_reason": "stop", "message": {
            "content": 'Here you go: {"action": "choose", "seller": "brand", "cell": "list", "reason": "cheaper"}'}}],
            "usage": {"prompt_tokens": 800, "completion_tokens": 40, "cost": 0.0002}}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class OpenAIStyleClient(unittest.TestCase):
    """The wire format against a local server. No outside network is touched."""

    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), _Chat)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.saved = {k: os.environ.get(k) for k in ("NO_PROXY", "no_proxy", "OPENROUTER_API_KEY")}
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
        os.environ.pop("OPENROUTER_API_KEY", None)
        _Chat.calls, _Chat.fail_first, _Chat.seen = 0, 0, []
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_request_shape_answer_and_cost(self):
        client = OpenAICompatClient("openrouter", "vendor/model-x", base_url=self.url, workers=1,
                                    price_in=100, price_out=500)
        back = ModelBackend(client, AnswerStore(), cap_nano=1_000_000_000)
        mv = back.decide([one_pick()])[0]
        self.assertEqual((mv.action, mv.target, mv.valid), ("choose", "brand", True))
        path, auth, body = _Chat.seen[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(auth, "Bearer placeholder-key-set-by-proxy")
        self.assertEqual(body["model"], "vendor/model-x")
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        sent = json.dumps(body)
        for hidden in ('\\"persona\\"', '\\"seed\\"', '\\"hid\\"', '"meta"'):
            self.assertNotIn(hidden, sent)
        self.assertEqual(back.stats["cost_nano"], 200_000)
        self.assertEqual(back.stats["served_by_other"], 1)

    def test_a_server_error_is_retried(self):
        _Chat.fail_first = 1
        client = OpenAICompatClient("openrouter", "m", base_url=self.url, workers=1, retries=2,
                                    price_in=100, price_out=500)
        import simengine.llm.clients as c
        saved, c.time.sleep = c.time.sleep, lambda s: None
        try:
            a = client.complete_many([Request("k", "sys", "user", "pick")])[0]
        finally:
            c.time.sleep = saved
        self.assertEqual((a.stop, _Chat.calls), ("end", 2))

    def test_specs(self):
        self.assertEqual(make_client("stand-in").provider, "stand-in")
        self.assertEqual(make_client("xai:grok-x").url, "https://api.x.ai/v1/chat/completions")
        with self.assertRaises(ValueError):
            make_client("just-a-name")


class _Log(list):
    known = ()


def _fake_sdk(log):
    """A fake of the `anthropic` package: enough to check what the adapter sends and reads."""
    class Msg:
        def __init__(self, model, stop="end_turn"):
            self.content = [types.SimpleNamespace(type="thinking", thinking=""),
                            types.SimpleNamespace(type="text", text='{"action": "choose", "seller": "brand", "cell": "list"}')]
            self.stop_reason, self.model = stop, model
            self.usage = types.SimpleNamespace(input_tokens=900, output_tokens=120)

    class Batches:
        def create(self, requests):
            log.append(("batch_create", [r["custom_id"] for r in requests]))
            self.ids = [r["custom_id"] for r in requests]
            return types.SimpleNamespace(id="batch_1")

        def retrieve(self, batch_id):
            return types.SimpleNamespace(processing_status="ended")

        def results(self, batch_id):
            log.append(("batch_results", batch_id))
            ids = getattr(self, "ids", None) or log.known
            return [types.SimpleNamespace(custom_id=i, result=types.SimpleNamespace(
                type="succeeded", message=Msg("claude-haiku-5-5"))) for i in ids]

    class Messages:
        batches = Batches()

        def create(self, **kw):
            log.append(("create", kw))
            return Msg(kw["model"])

    class BetaMessages:
        def create(self, **kw):
            log.append(("beta_create", kw))
            return Msg("claude-opus-4-8")            # the fallback model answered

    class Client:
        messages = Messages()
        beta = types.SimpleNamespace(messages=BetaMessages())

    mod = types.ModuleType("anthropic")
    mod.Anthropic = Client
    mod.APIError = type("APIError", (Exception,), {})
    t = types.ModuleType("anthropic.types")
    p = types.ModuleType("anthropic.types.message_create_params")
    p.MessageCreateParamsNonStreaming = lambda **kw: kw
    m = types.ModuleType("anthropic.types.messages")
    bp = types.ModuleType("anthropic.types.messages.batch_create_params")
    bp.Request = lambda **kw: kw
    return {"anthropic": mod, "anthropic.types": t, "anthropic.types.message_create_params": p,
            "anthropic.types.messages": m, "anthropic.types.messages.batch_create_params": bp}


class ClaudeAdapter(unittest.TestCase):
    """Checked against a fake of the SDK. The real service was never called from the build."""

    def setUp(self):
        self.log = _Log()
        self.mods = _fake_sdk(self.log)
        self.saved = {k: sys.modules.get(k) for k in self.mods}
        sys.modules.update(self.mods)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def test_direct_call_sends_effort_and_records_who_answered(self):
        back = ModelBackend(make_client("anthropic:claude-opus-5-6", workers=1), AnswerStore(), cap_nano=10 ** 12)
        mv = back.decide([one_pick()])[0]
        kind, kw = self.log[0]
        self.assertEqual(kind, "beta_create")
        self.assertEqual(kw["model"], "claude-opus-5-6")
        self.assertEqual(kw["output_config"], {"effort": "medium"})
        self.assertEqual(kw["fallbacks"], "default")
        self.assertNotIn("temperature", kw)
        self.assertNotIn("thinking", kw)
        self.assertTrue(mv.valid)
        self.assertEqual(back.stats["served_by_other"], 1)
        self.assertEqual(back.stats["cost_nano"], 900 * 4000 + 120 * 20000)

    def test_the_small_model_is_called_without_the_fallback(self):
        back = ModelBackend(make_client("anthropic:claude-haiku-5-5", workers=1), AnswerStore(), cap_nano=10 ** 12)
        back.decide([one_pick()])
        self.assertEqual(self.log[0][0], "create")
        self.assertEqual(back.stats["served_by_other"], 0)
        self.assertEqual(back.stats["cost_nano"], 900 * 100 + 120 * 500)

    def test_a_batch_is_half_price_and_is_read_again_after_a_restart(self):
        store = AnswerStore()
        client = make_client("anthropic:claude-haiku-5-5", batch=True, poll_seconds=0)
        back = ModelBackend(client, store, cap_nano=10 ** 12)
        back.decide([one_pick(1), one_pick(2)])
        self.assertEqual(self.log[0][0], "batch_create")
        self.assertEqual(back.stats["cost_nano"], 2 * (900 * 100 + 120 * 500) // 2)
        # a batch that was sent before a stop is read again, not sent again
        store2 = AnswerStore()
        back2 = ModelBackend(make_client("anthropic:claude-haiku-5-5", batch=True, poll_seconds=0), store2,
                             cap_nano=10 ** 12)
        req = back2._request(one_pick(3))
        store2.note_batch("batch_old", "anthropic", "claude-haiku-5-5", [req.key[:40]])
        self.log.clear()
        self.log.known = [req.key[:40]]
        back2.client._client.messages.batches.ids = None
        back2.decide([one_pick(3)])
        self.assertEqual([k for k, _ in self.log], ["batch_results"])
        self.assertEqual(store2.open_batches("anthropic", "claude-haiku-5-5"), [])


if __name__ == "__main__":
    unittest.main()
