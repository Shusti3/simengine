"""The sandbox: the mock store and inbox, the agents inside it, the model adapters, the HTTP face."""

import json
import os
import sys
import threading
import types
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

from simengine.actors.seller import Silent, load_playbook
from simengine.decisions import Decision
from simengine.driver import ScriptedBackend, run_many
from simengine.engine import RunSpec
from simengine.experiments.base import Ctx
from simengine.infer import logit
from simengine.llm import AnswerStore, MockClient, make_client
from simengine.llm.backend import SpendCapReached
from simengine.llm.clients import OpenAICompatClient
from simengine.runner import make_backend, run_experiments
from simengine.sandbox import (Browser, SandboxBackend, Session, ToolAgent, Turn, calls_for, candidate_of,
                               first_message, product_doc, system_prompt)
from simengine.sandbox import agents as sandbox_agents
from simengine.sandbox.http import serve

SEED = 20270101


class _Spy(ScriptedBackend):
    def __init__(self):
        super().__init__()
        self.seen = {"pick": [], "talk": [], "gatekeep": []}

    def decide(self, decisions):
        for d in decisions:
            self.seen[d.kind].append(d)
        return super().decide(decisions)


def _decisions():
    spy = _Spy()
    ctx = Ctx(spy, seed=SEED, n=40)
    ctx.run(ctx.population(), ctx.world("today_chatgpt"), load_playbook("options_first"))
    ctx.run(ctx.population(), ctx.world("today_gemini"), load_playbook("club_proactive_v1"))
    return spy.seen


SEEN = _decisions()


def _lives(backend, world="today_gemini", n=60, policy=None):
    ctx = Ctx(backend, seed=SEED, n=n)
    return run_many([RunSpec(hh, mk, ctx.world(world), policy or load_playbook("club_proactive_v1"), SEED, 180)
                     for hh, mk in ctx.population()], backend)


class TheWorld(unittest.TestCase):
    def test_a_product_document_turns_back_into_the_same_candidate(self):
        for d in SEEN["pick"][:40]:
            for c in d.obs["candidates"]:
                self.assertEqual(candidate_of(product_doc(c, "x")), c)

    def test_everything_opened_gives_back_the_decisions_own_situation(self):
        for kind in ("pick", "talk", "gatekeep"):
            for d in SEEN[kind][:25]:
                s = Session(d, page_size=2)
                Browser(ScriptedBackend()).browse(s)
                self.assertEqual(s.observation(), d.obs)

    def test_nothing_is_known_of_a_product_that_was_not_opened(self):
        d = next(d for d in SEEN["pick"] if len(d.obs["candidates"]) >= 3)
        s = Session(d)
        page = s.call("search_catalog")
        self.assertEqual(len(page["products"]), len(d.obs["candidates"]))
        self.assertEqual(set(page["products"][0]), {"id", "title", "seller", "position", "price_from"}
                         | ({"sponsored"} if page["products"][0].get("sponsored") else set()))
        self.assertEqual(s.observation()["candidates"], [])
        s.call("get_product", {"id": page["products"][1]["id"]})
        self.assertEqual([c["seller"] for c in s.observation()["candidates"]], [page["products"][1]["id"]])

    def test_the_catalog_comes_in_pages(self):
        d = next(d for d in SEEN["pick"] if len(d.obs["candidates"]) >= 3)
        s = Session(d, page_size=2)
        first = s.call("search_catalog")
        self.assertEqual(len(first["products"]), 2)
        self.assertTrue(first["pagination"]["has_next_page"])
        rest = s.call("search_catalog", {"cursor": first["pagination"]["cursor"]})
        self.assertFalse(rest["pagination"]["has_next_page"])
        self.assertEqual(len(s.listed), len(d.obs["candidates"]))
        self.assertIn("error", s.call("search_catalog", {"cursor": "nonsense"}))

    def test_a_checkout_is_created_then_completed_and_the_turn_ends(self):
        d = SEEN["pick"][0]
        s = Session(d)
        c = d.obs["candidates"][0]
        cell = c["offers"][0]["cells"][0]
        self.assertIn("error", s.call("complete_checkout", {"id": "cs_1"}))
        ck = s.call("create_checkout", {"product_id": c["seller"], "option_id": cell["cell"]})
        self.assertEqual((ck["status"], ck["totals"][0]["amount"]), ("ready_for_complete", cell["price"]))
        self.assertEqual(ck["line_items"][0]["item"]["id"], c["seller"])
        self.assertFalse(s.done)
        done = s.call("complete_checkout", {"id": ck["id"], "reason": "because"})
        self.assertEqual(done["status"], "completed")
        self.assertEqual((s.move.action, s.move.target, s.move.cell, s.move.reason),
                         ("choose", c["seller"], cell["cell"], "because"))
        self.assertEqual(s.call("leave")["error"]["code"], "session_ended")
        self.assertTrue(s.bought_unopened())            # it bought without opening the product

    def test_bad_calls_are_refused_and_never_end_the_turn(self):
        d = SEEN["pick"][0]
        s = Session(d)
        for name, args in (("no_such_tool", {}), ("get_product", {}), ("get_product", {"id": "nobody"}),
                           ("create_checkout", {"product_id": d.obs["candidates"][0]["seller"], "option_id": "zz"}),
                           ("flag", {"id": "x", "as": "nonsense"}), ("wait", {"days": "soon"}),
                           ("drop_message", {"id": "m1"})):
            self.assertIn("error", s.call(name, args), name)
        self.assertFalse(s.done)
        self.assertEqual([ok for _, _, ok in s.trace], [False] * 7)
        self.assertFalse(s.result().valid)               # no call ended the turn: the engine gets the fallback

    def test_a_hold_needs_terms_that_allow_it(self):
        d = next(d for d in SEEN["pick"] for c in d.obs["candidates"] for o in c["offers"] for cell in o["cells"]
                 if cell["terms"]["hold_days"] > 0)
        brand = next(c for c in d.obs["candidates"] if any(cell["terms"]["hold_days"] > 0 for o in c["offers"]
                                                           for cell in o["cells"]))
        cells = [cell for o in brand["offers"] for cell in o["cells"]]
        plain = next(c for c in cells if c["terms"]["hold_days"] == 0)
        held = next(c for c in cells if c["terms"]["hold_days"] > 0)
        s = Session(d)
        a = s.call("create_checkout", {"product_id": brand["seller"], "option_id": plain["cell"]})
        self.assertFalse(a["hold"]["available"])
        self.assertEqual(s.call("hold_checkout", {"id": a["id"]})["error"]["code"], "hold_not_available")
        b = s.call("create_checkout", {"product_id": brand["seller"], "option_id": held["cell"]})
        self.assertEqual(s.call("hold_checkout", {"id": b["id"]})["status"], "held")
        self.assertEqual((s.move.action, s.move.cell), ("hold", held["cell"]))

    def test_the_inbox(self):
        d = SEEN["gatekeep"][0]
        s = Session(d)
        listed = s.call("list_inbox")["messages"]
        self.assertEqual(len(listed), 1)
        self.assertNotIn("offer", listed[0])
        self.assertNotIn("offer", s.observation()["message"])          # unread: only the first line is known
        msg = s.call("read_message", {"id": "m1"})["message"]
        self.assertEqual({k: v for k, v in msg.items() if k != "id"}, d.obs["message"])
        s.call("flag", {"id": "m1", "as": "ad"})
        s.call("remember_store", {"id": "m1"})
        s.call("act_on_offer", {"id": "m1", "compare_first": True})
        self.assertEqual((s.move.action, s.move.flags, s.move.save_default, s.move.compare),
                         ("act", ("ad",), True, True))

    def test_every_scripted_move_can_be_carried_out_with_calls(self):
        be = ScriptedBackend()
        for kind in ("pick", "talk", "gatekeep"):
            for d in SEEN[kind][:60]:
                want = be.decide([d])[0]
                s = Session(d)
                for name, args in calls_for(want, kind):
                    self.assertNotIn("error", s.call(name, args), (name, args))
                self.assertEqual(s.move, want)


class BrowserHarness(unittest.TestCase):
    def test_through_the_sandbox_with_everything_opened_lives_do_not_change(self):
        for world in ("today_gemini", "today_chatgpt", "today_autobuy", "today_guest"):
            plain = _lives(ScriptedBackend(), world)
            be = SandboxBackend(Browser(ScriptedBackend()), page_size=2)
            self.assertEqual([r.digest for r in _lives(be, world)], [r.digest for r in plain], world)
            self.assertEqual(sum(f["fallbacks"] for f in be.funnel.values()), 0)

    def test_what_is_not_opened_is_not_bought(self):
        be = SandboxBackend(Browser(ScriptedBackend(), open_first=1))
        _lives(be, n=90)
        f = be.funnel["pick"]
        self.assertEqual(f["opened"], f["sessions"])
        self.assertEqual(f["bought_unopened"], 0)
        self.assertLess(f["ours_opened"], f["ours_available"])
        self.assertEqual(f["ours_bought"], f["ours_opened"])      # one product opened: it is the one bought
        full = SandboxBackend(Browser(ScriptedBackend()))
        _lives(full, n=90)
        self.assertEqual(full.funnel["pick"]["ours_opened"], full.funnel["pick"]["ours_available"])
        with self.assertRaises(ValueError):
            Browser(ScriptedBackend(), open_first=0)

    def test_a_silent_seller_adds_exactly_nothing_in_the_sandbox(self):
        a = _lives(SandboxBackend(Browser(ScriptedBackend(), 2)), policy=Silent())
        b = _lives(SandboxBackend(Browser(ScriptedBackend(), 2)), policy=Silent())
        self.assertEqual(sum(x.profit - y.profit for x, y in zip(a, b)), 0)


class _Plan:
    """A fake chat that plays a fixed list of turns."""
    turns = []

    def __init__(self, client, system, user, tools, meta=None):
        self.left = list(type(self).turns)
        self.given, self.said = [], []
        type(self).last = self

    def step(self):
        return self.left.pop(0) if self.left else Turn(stop="end")

    def give(self, results):
        self.given.append(results)

    def say(self, text):
        self.said.append(text)


class ToolLoop(unittest.TestCase):
    def setUp(self):
        self.saved = sandbox_agents.open_chat

    def tearDown(self):
        sandbox_agents.open_chat = self.saved

    def _agent(self, turns, **kw):
        plan = type("P", (_Plan,), {"turns": turns})
        sandbox_agents.open_chat = plan
        client = types.SimpleNamespace(provider="fake", model="m", params=lambda: "p", price=lambda: (100, 500))
        return ToolAgent(client, AnswerStore(), workers=1, **kw), plan

    def test_the_stand_in_behind_the_whole_loop_reproduces_the_scripted_lives(self):
        for world in ("today_gemini", "today_chatgpt"):
            be = SandboxBackend(ToolAgent(MockClient()))
            self.assertEqual([r.digest for r in _lives(be, world)],
                             [r.digest for r in _lives(ScriptedBackend(), world)], world)
            self.assertEqual(be.funnel["pick"]["fallbacks"], 0)
            self.assertGreater(be.stats["model_turns"], be.stats["sessions"])

    def test_a_stored_conversation_replays_without_the_model(self):
        store = AnswerStore()
        first = SandboxBackend(ToolAgent(MockClient(), store))
        a = _lives(first, n=30)
        again = SandboxBackend(ToolAgent(MockClient(), store))
        b = _lives(again, n=30)
        self.assertEqual([r.digest for r in a], [r.digest for r in b])
        self.assertEqual(again.stats["from_store"], again.stats["sessions"])
        self.assertEqual(again.stats["model_turns"], 0)

    def test_calls_are_run_results_go_back_and_the_turn_ends(self):
        d = SEEN["pick"][0]
        c = d.obs["candidates"][0]
        cell = c["offers"][0]["cells"][0]["cell"]
        agent, plan = self._agent([
            Turn([("a", "search_catalog", {})], stop="tool_use", tokens_in=100, tokens_out=10, cost_nano=15),
            Turn([("b", "get_product", {"id": c["seller"]}), ("c", "get_product", {"id": "nobody"})],
                 stop="tool_use", cost_nano=5),
            Turn([("d", "create_checkout", {"product_id": c["seller"], "option_id": cell})], stop="tool_use"),
            Turn([("e", "complete_checkout", {"id": "cs_1"})], stop="tool_use")])
        mv = SandboxBackend(agent).decide([d])[0]
        self.assertEqual((mv.action, mv.target, mv.cell, mv.valid), ("choose", c["seller"], cell, True))
        chat = plan.last
        self.assertEqual(len(chat.given), 3)                     # nothing goes back after the call that ends it
        self.assertEqual([r[0] for r in chat.given[1]], ["b", "c"])
        self.assertEqual([r[2] for r in chat.given[1]], [False, True])        # the unknown product is an error
        self.assertIn("product", json.loads(chat.given[1][0][1]))
        self.assertEqual((agent.stats["model_turns"], agent.stats["cost_nano"], agent.stats["tokens_in"]),
                         (4, 20, 100))

    def test_a_model_that_only_talks_is_nudged_once_then_gets_the_fallback(self):
        agent, plan = self._agent([Turn(text="I think the first one is best."), Turn(text="Really.")])
        mv = SandboxBackend(agent).decide([SEEN["pick"][0]])[0]
        self.assertFalse(mv.valid)
        self.assertEqual(len(plan.last.said), 1)
        self.assertEqual(agent.stats["nudges"], 1)

    def test_refusal_error_and_running_out_of_steps_all_end_in_the_fallback(self):
        for turns, stat in (([Turn(stop="refusal")], "refusals"), ([Turn(stop="error:http_500")], "errors"),
                            ([Turn([("a", "search_catalog", {})], stop="tool_use")] * 5, "out_of_steps")):
            agent, _ = self._agent(turns, max_steps=3)
            be = SandboxBackend(agent)
            mv = be.decide([SEEN["pick"][0]])[0]
            self.assertFalse(mv.valid, stat)
            self.assertEqual(agent.stats[stat], 1, stat)
            self.assertEqual(be.funnel["pick"]["fallbacks"], 1)

    def test_the_cap_stops_new_conversations(self):
        agent, _ = self._agent([Turn([("a", "leave", {})], stop="tool_use", cost_nano=50)], cap_nano=40)
        be = SandboxBackend(agent)
        be.decide([SEEN["pick"][0]])
        with self.assertRaises(SpendCapReached):
            be.decide([SEEN["pick"][1]])

    def test_the_cap_stops_a_conversation_between_two_model_turns(self):
        look = Turn([("a", "search_catalog", {})], stop="tool_use", cost_nano=30)
        agent, plan = self._agent([look, look, look, Turn([("z", "leave", {})], stop="tool_use", cost_nano=30)],
                                  cap_nano=40)
        with self.assertRaises(SpendCapReached):
            SandboxBackend(agent).decide([SEEN["pick"][0]])
        self.assertEqual(len(plan.last.left), 2)                     # two turns were paid for, no third began
        self.assertEqual(agent.stats["stopped_by_cap"], 1)
        self.assertEqual(agent.store.spent_nano("m"), 60)            # what was spent is on record

    def test_the_cap_counts_what_earlier_runs_spent_on_the_same_store(self):
        agent, _ = self._agent([Turn([("a", "leave", {})], stop="tool_use", cost_nano=50)], cap_nano=40)
        SandboxBackend(agent).decide([SEEN["pick"][0]])
        later, plan = self._agent([Turn([("a", "leave", {})], stop="tool_use", cost_nano=1)], cap_nano=40)
        later.store = agent.store
        plan.last = None
        with self.assertRaises(SpendCapReached):
            SandboxBackend(later).decide([SEEN["pick"][1]])
        self.assertIsNone(plan.last)                                 # nothing was sent

    def test_a_conversation_cut_short_is_asked_again_and_never_replayed(self):
        d = SEEN["pick"][0]
        for cut in ([Turn([("a", "search_catalog", {})], stop="tool_use", cost_nano=30)] * 3,     # by the cap
                    [Turn([("a", "search_catalog", {})], stop="tool_use", cost_nano=5),
                     Turn(stop="error:http_500")]):                                               # by an error
            agent, _ = self._agent(cut, cap_nano=40)
            try:
                SandboxBackend(agent).decide([d])
            except SpendCapReached:
                pass
            again, plan = self._agent([Turn([("z", "leave", {})], stop="tool_use", cost_nano=1)], cap_nano=10 ** 6)
            again.store = agent.store
            mv = SandboxBackend(again).decide([d])[0]
            self.assertEqual((mv.action, again.stats["from_store"], again.stats["model_turns"]), ("none", 0, 1))
            third, _ = self._agent([], cap_nano=10 ** 6)
            third.store = agent.store
            SandboxBackend(third).decide([d])                        # the finished conversation does replay
            self.assertEqual((third.stats["from_store"], third.stats["model_turns"]), (1, 0))

    def test_the_first_message_holds_the_briefing_and_never_the_store(self):
        d = next(d for d in SEEN["pick"] if len(d.obs["candidates"]) >= 2)
        text = system_prompt() + first_message(Session(d))
        for c in d.obs["candidates"]:
            self.assertNotIn(c["name"], text)
        self.assertIn('"budget"', text)
        g = SEEN["gatekeep"][0]
        self.assertNotIn(g.obs["message"]["text"], first_message(Session(g)))
        for hidden in ('"persona"', '"seed"', '"hid"'):
            self.assertNotIn(hidden, text)


class _ToolServer(BaseHTTPRequestHandler):
    """A fake OpenAI-style service that shops: search, open the first product, check out, complete."""
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append(body)
        last = body["messages"][-1]

        def call(i, name, args):
            return {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}

        if last["role"] == "user":
            calls = [call(1, "search_catalog", {})]
        else:
            data = json.loads(last["content"])
            if "products" in data:
                calls = [call(2, "get_product", {"id": data["products"][0]["id"]})]
            elif "product" in data:
                p = data["product"]
                calls = [call(3, "create_checkout", {"product_id": p["id"],
                                                     "option_id": p["offers"][0]["options"][0]["id"]})]
            else:
                calls = [call(4, "complete_checkout", {"id": data["id"], "reason": "first one"})]
        reply = {"model": "vendor/model-x", "choices": [{"finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": None, "tool_calls": calls, "reasoning": "kept by the provider"}}],
            "usage": {"prompt_tokens": 500, "completion_tokens": 20, "cost": 0.0001}}
        out = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


class _Local(unittest.TestCase):
    def setUp(self):
        self.saved_env = {k: os.environ.get(k) for k in ("NO_PROXY", "no_proxy", "OPENROUTER_API_KEY")}
        os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
        os.environ.pop("OPENROUTER_API_KEY", None)

    def tearDown(self):
        for k, v in self.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class OpenAIStyleTools(_Local):
    """The wire format of a tool conversation against a local server. No outside network is touched."""

    def setUp(self):
        super().setUp()
        self.server = HTTPServer(("127.0.0.1", 0), _ToolServer)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        _ToolServer.seen = []

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def test_a_whole_shopping_trip(self):
        client = OpenAICompatClient("openrouter", "vendor/model-x", workers=1, price_in=100, price_out=500,
                                    base_url=f"http://127.0.0.1:{self.server.server_port}/v1")
        agent = ToolAgent(client, AnswerStore(), cap_nano=10 ** 9, workers=1)
        d = SEEN["pick"][0]
        mv = SandboxBackend(agent).decide([d])[0]
        first = d.obs["candidates"][0]
        self.assertEqual((mv.action, mv.target, mv.reason, mv.valid), ("choose", first["seller"], "first one", True))
        bodies = _ToolServer.seen
        self.assertEqual(len(bodies), 4)
        self.assertEqual(bodies[0]["tools"][0]["type"], "function")
        names = [t["function"]["name"] for t in bodies[0]["tools"]]
        self.assertIn("complete_checkout", names)
        params = bodies[0]["tools"][names.index("get_product")]["function"]["parameters"]
        self.assertEqual((params["type"], params["required"], params["additionalProperties"]), ("object", ["id"], False))
        self.assertNotIn("optional", json.dumps(bodies[0]["tools"]))
        self.assertEqual([m["role"] for m in bodies[1]["messages"]], ["system", "user", "assistant", "tool"])
        back = bodies[1]["messages"][2]
        self.assertEqual(set(back), {"role", "content", "tool_calls"})       # provider extras are not sent back
        self.assertEqual(bodies[1]["messages"][3]["tool_call_id"], "c1")
        for hidden in ('\\"persona\\"', '\\"seed\\"', '\\"hid\\"', first["name"]):
            self.assertNotIn(hidden, json.dumps(bodies[0]))
        self.assertEqual(agent.stats["cost_nano"], 4 * 100_000)
        self.assertEqual(agent.stats["model_turns"], 4)


def _fake_sdk(log, script):
    class Msg:
        def __init__(self, model, blocks, stop):
            self.content, self.stop_reason, self.model = blocks, stop, model
            self.usage = types.SimpleNamespace(input_tokens=700, output_tokens=60)

    class Messages:
        def create(self, **kw):
            log.append(("create", kw))
            return Msg(kw["model"], *script(kw))

    class BetaMessages:
        def create(self, **kw):
            log.append(("beta_create", kw))
            return Msg(kw["model"], *script(kw))

    class Client:
        messages = Messages()
        beta = types.SimpleNamespace(messages=BetaMessages())

    mod = types.ModuleType("anthropic")
    mod.Anthropic = Client
    mod.APIError = type("APIError", (Exception,), {})
    return {"anthropic": mod}


class ClaudeTools(unittest.TestCase):
    """Checked against a fake of the SDK. The real service was never called from the build."""

    def setUp(self):
        self.log = []
        self.cut_off = False
        self.d = SEEN["gatekeep"][0]

        def script(kw):
            think = types.SimpleNamespace(type="thinking", thinking="", signature="sig")
            use = lambda i, name, args: types.SimpleNamespace(type="tool_use", id=f"toolu_{i}", name=name, input=args)
            n = sum(1 for m in kw["messages"] if m["role"] == "assistant")
            if n == 0:
                return [think, use(1, "list_inbox", {})], "tool_use"
            if n == 1:
                return [think, use(2, "read_message", {"id": "m1"})], "tool_use"
            if n == 2:                                   # prose and no call: the harness asks again
                return [think, types.SimpleNamespace(type="text", text="I would show it to the owner.")], "end_turn"
            if self.cut_off:                             # cut off by the token limit: its call must not run
                return [think, use(3, "mute_sender", {"id": "m1"})], "max_tokens"
            return [think, use(4, "relay_to_owner", {"id": "m1", "reason": "timely"})], "tool_use"

        self.mods = _fake_sdk(self.log, script)
        self.saved = {k: sys.modules.get(k) for k in self.mods}
        sys.modules.update(self.mods)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v

    def test_the_request_and_the_loop_follow_the_sdk(self):
        client = make_client("anthropic:claude-opus-5-6", workers=1)
        agent = ToolAgent(client, AnswerStore(), cap_nano=10 ** 12, workers=1)
        mv = SandboxBackend(agent).decide([self.d])[0]
        self.assertEqual((mv.action, mv.reason, mv.valid), ("relay", "timely", True))
        kinds = [k for k, _ in self.log]
        self.assertEqual(kinds, ["beta_create"] * 4)
        kw = self.log[0][1]
        self.assertEqual(kw["model"], "claude-opus-5-6")
        self.assertEqual(kw["output_config"], {"effort": "medium"})
        self.assertEqual(kw["fallbacks"], "default")
        for absent in ("temperature", "thinking", "tool_choice"):
            self.assertNotIn(absent, kw)
        tool = kw["tools"][0]
        self.assertEqual(set(tool), {"name", "description", "input_schema"})
        self.assertEqual(tool["input_schema"]["type"], "object")
        self.assertEqual(kw["system"], system_prompt())
        final = self.log[-1][1]["messages"][:7]          # the conversation as the last request saw it
        self.assertEqual([m["role"] for m in final], ["user", "assistant", "user", "assistant", "user",
                                                      "assistant", "user"])
        self.assertEqual(final[1]["content"][0].type, "thinking")         # the answer goes back unchanged
        result = final[2]["content"][0]
        self.assertEqual((result["type"], result["tool_use_id"]), ("tool_result", "toolu_1"))
        self.assertIn("messages", json.loads(result["content"]))
        self.assertNotIn("is_error", result)
        self.assertIsInstance(final[6]["content"], str)                   # the nudge after the answer in prose
        self.assertEqual(agent.stats["nudges"], 1)
        self.assertEqual(agent.stats["cost_nano"], 4 * (700 * 4000 + 60 * 20000))

    def test_a_cut_off_answer_runs_no_call_and_ends_in_the_fallback(self):
        self.cut_off = True
        agent = ToolAgent(make_client("anthropic:claude-opus-5-6", workers=1), AnswerStore(), cap_nano=10 ** 12,
                          workers=1)
        be = SandboxBackend(agent)
        mv = be.decide([self.d])[0]
        self.assertFalse(mv.valid)
        self.assertNotEqual(mv.action, "mute")
        self.assertEqual(agent.stats["cut_off"], 1)
        self.assertEqual(len(self.log), 4)                                # and the conversation is not continued

    def test_an_api_error_ends_in_the_fallback(self):
        client = make_client("anthropic:claude-haiku-5-5", workers=1)
        err = self.mods["anthropic"].APIError

        def boom(**kw):
            raise err("down")
        client._client.messages.create = boom
        agent = ToolAgent(client, AnswerStore(), cap_nano=10 ** 12, workers=1)
        mv = SandboxBackend(agent).decide([self.d])[0]
        self.assertFalse(mv.valid)
        self.assertEqual(agent.stats["errors"], 1)


class OverHttp(_Local):
    def _get(self, url):
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.loads(r.read())

    def _post(self, url, body=None):
        req = urllib.request.Request(url, data=json.dumps(body or {}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def test_a_shopping_trip_over_http(self):
        d = SEEN["pick"][0]
        session = Session(d)
        server, url = serve(session)
        try:
            prof = self._get(url + "/.well-known/ucp")
            self.assertIn("Not a conformant endpoint", prof["note"])
            brief = self._get(url + "/briefing")
            self.assertEqual(brief["kind"], "pick")
            self.assertIn("complete_checkout", [t["name"] for t in brief["tools"]])
            products = self._get(url + "/catalog/search")["products"]
            pid = products[0]["id"]
            product = self._get(url + f"/catalog/products/{pid}")["product"]
            ck = self._post(url + "/checkout-sessions",
                            {"product_id": pid, "option_id": product["offers"][0]["options"][0]["id"]})
            self.assertFalse(self._get(url + "/result")["done"])
            with self.assertRaises(urllib.error.HTTPError) as bad:
                self._post(url + "/tools/get_product", {"id": "nobody"})
            self.assertEqual(bad.exception.code, 400)
            with self.assertRaises(urllib.error.HTTPError) as lost:
                self._get(url + "/nowhere")
            self.assertEqual(lost.exception.code, 404)
            self.assertEqual(self._post(url + f"/checkout-sessions/{ck['id']}/complete")["status"], "completed")
            result = self._get(url + "/result")
        finally:
            server.shutdown()
            server.server_close()
        self.assertTrue(result["done"])
        self.assertEqual((result["move"]["action"], result["move"]["target"]), ("choose", pid))
        self.assertEqual(session.move.target, pid)

    def test_the_inbox_over_http(self):
        session = Session(SEEN["gatekeep"][0])
        server, url = serve(session)
        try:
            mid = self._get(url + "/inbox")["messages"][0]["id"]
            self.assertIn("text", self._get(url + f"/inbox/{mid}")["message"])
            self._post(url + "/tools/file_message", {"id": mid})
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(session.move.action, "file")


class Specs(unittest.TestCase):
    def test_agent_specs(self):
        be, personas, planted = make_backend("sandbox:scripted")
        self.assertEqual((be.name, planted), ("sandbox:browser(scripted, opens everything)", True))
        be, _, _ = make_backend("sandbox:scripted@2")
        self.assertEqual(be.agent.open_first, 2)
        be, _, planted = make_backend("sandbox-tools:stand-in")
        self.assertTrue(planted)
        self.assertIn("Stand-in", be.evidence)
        with self.assertRaises(ValueError):
            make_backend("sandbox-tools:openrouter:vendor/model")          # a real model needs a spend cap
        be, personas, planted = make_backend("sandbox:openrouter:vendor/model@3", offline=True, price_in=1,
                                             price_out=1)
        self.assertEqual((be.agent.open_first, personas, planted), (3, ("openrouter:vendor/model",), False))

    def test_a_run_through_the_sandbox_has_the_hash_of_the_plain_run(self):
        plain = run_experiments(["P1_timing", "E2_default"], n=60)
        boxed = run_experiments(["P1_timing", "E2_default"], n=60, agent="sandbox:scripted")
        loop = run_experiments(["P1_timing"], n=60, agent="sandbox-tools:stand-in")
        strip = lambda run, k: [(t["title"], t["rows"]) for e in run["experiments"] if e["key"] == k
                                for t in e["tables"]]
        for key in ("P1_timing", "E2_default"):
            self.assertEqual(strip(plain, key), strip(boxed, key))
        self.assertEqual(strip(plain, "P1_timing"), strip(loop, "P1_timing"))
        self.assertIn("sandbox", boxed["meta"]["evidence"])


class NothingToEstimate(unittest.TestCase):
    def test_a_ratio_over_a_price_effect_that_is_not_there_is_refused(self):
        with self.assertRaises(ValueError):
            logit._ratio_ci([0.1, 0.0], [[1.0, 0.0], [0.0, 1.0]], 0, 1)
        with self.assertRaises(ValueError):                          # the denominator is inside its own noise
            logit._ratio_ci([0.1, 1e-9], [[1.0, 0.0], [0.0, 1.0]], 0, 1)
        r, lo, hi = logit._ratio_ci([2.0, -4.0], [[0.01, 0.0], [0.0, 0.01]], 0, 1)
        self.assertAlmostEqual(r, 0.5)
        self.assertLess(lo, r)

    def test_an_agent_that_sees_one_product_fails_the_check_and_the_run_goes_on(self):
        run = run_experiments(["E1_cues", "P1_timing"], n=60, agent="sandbox:scripted@1")
        e1, p1 = run["experiments"]
        self.assertTrue(all(row[2] == "not measurable" for row in e1["tables"][0]["rows"]))
        self.assertTrue(e1["checks"] and not any(c["ok"] for c in e1["checks"]))
        self.assertTrue(p1["tables"])


if __name__ == "__main__":
    unittest.main()
