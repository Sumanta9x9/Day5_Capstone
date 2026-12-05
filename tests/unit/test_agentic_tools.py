"""Typed tools bound to an LLM reasoning node: tenant injection, call cap, merge of widened evidence, engine integration."""
import pytest
from langchain_core.messages import AIMessage

from healthrag.config import settings
from healthrag.tools.retriever import multi_hop_subgraph_retriever


class ScriptedLLM:
    """Stands in for a tool-calling chat model: replays a script of AIMessages (tool-call turns, then a final answer)."""

    def __init__(self, script, final="- Final answer. [Source: doc | x]"):
        self.script, self.final, self.seen, self.tools_bound = list(script), final, [], False

    def bind_tools(self, tools):
        self.tools_bound = True
        outer = self

        class Bound:                                   # the tool-enabled model replays the script; the plain model just answers
            def invoke(self, msgs):
                outer.seen.append(msgs)
                return outer.script.pop(0) if outer.script else AIMessage(content=outer.final)
        return Bound()

    def invoke(self, msgs):
        self.seen.append(msgs)
        return AIMessage(content=self.final)


def _call(name, args, i=1):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"c{i}"}])


@pytest.fixture
def ctx():
    from healthrag.adapters.graph_vector import GraphVectorStore
    from healthrag.graph.retrieval import Subgraph
    return GraphVectorStore(), lambda: Subgraph.__new__(Subgraph)


def test_tenant_is_not_in_the_model_visible_schema():
    props = multi_hop_subgraph_retriever.tool_call_schema.model_json_schema()["properties"]
    assert "hospital_tenant_id" not in props and "seed_entities" in props


def test_model_cannot_choose_the_tenant_and_widened_edges_are_merged(ctx):
    from healthrag.graph.agentic import run_tool_loop
    from healthrag.graph.retrieval import Subgraph
    store, _ = ctx
    sg = Subgraph(seeds=[], edges=[], chunks=[], entities={})
    llm = ScriptedLLM([_call("multi_hop_subgraph_retriever",
                             {"seed_entities": ["drug:warfarin"], "max_hops": 9, "hospital_tenant_id": "hospital_beta"})])
    out = run_tool_loop(llm, "SYS", "q?", "hospital_alpha", sg, store, lambda: {})
    assert out["tool_trace"][0]["tool"] == "multi_hop_subgraph_retriever" and out["tool_trace"][0]["ok"]
    assert out["tool_trace"][0]["new_edges"] > 0                 # alpha data was read although the model asked for beta
    assert len(out["sg"].edges) == out["tool_trace"][0]["new_edges"] and out["sg"].entities
    assert out["answer"].startswith("- Final answer")


def test_tool_calls_are_capped_and_unknown_tools_reported(ctx):
    from healthrag.graph.agentic import run_tool_loop
    from healthrag.graph.retrieval import Subgraph
    store, _ = ctx
    sg = Subgraph(seeds=[], edges=[], chunks=[], entities={})
    script = [_call("resolve_term", {"term": "warfarin"}, i) for i in range(10)] + [_call("nope", {}, 99)]
    llm = ScriptedLLM(script)
    out = run_tool_loop(llm, "SYS", "q?", "hospital_alpha", sg, store, lambda: {}, max_calls=3)
    assert len(out["tool_trace"]) == 3 and all(t["tool"] == "resolve_term" for t in out["tool_trace"])
    assert out["answer"]                                           # after the cap the model must answer without tools


def test_unknown_tool_name_does_not_crash(ctx):
    from healthrag.graph.agentic import run_tool_loop
    from healthrag.graph.retrieval import Subgraph
    store, _ = ctx
    out = run_tool_loop(ScriptedLLM([_call("rm_rf", {})]), "S", "q", "hospital_alpha",
                        Subgraph(seeds=[], edges=[], chunks=[], entities={}), store, lambda: {})
    assert out["tool_trace"][0]["ok"] is False


def test_engine_agentic_mode_routes_through_reason_node(monkeypatch):
    from healthrag.graph import workflow
    monkeypatch.setattr(settings, "llm_mode", "live")
    monkeypatch.setattr(settings, "load_test_mode", False)
    monkeypatch.setattr(settings, "agentic_mode", "always")
    monkeypatch.setattr(workflow, "get_llm", lambda model=None, temperature=None: ScriptedLLM([_call("resolve_term", {"term": "Biaxin"})],
                                                                                              final="- Clarithromycin inhibits CYP3A4."))
    eng = workflow.Engine()
    st = eng.run("Which formulary drug that is metabolised by CYP2C9 is affected by fluconazole?", "hospital_alpha")
    assert st["tool_trace"] and st["tool_trace"][0]["tool"] == "resolve_term"
    assert "Clarithromycin" in st["answer"]
    monkeypatch.setattr(settings, "agentic_mode", "off")
    eng.cache.clear()
    assert "tool_trace" not in eng.run("Which formulary drug that is metabolised by CYP2C9 is affected by fluconazole?", "hospital_alpha")
