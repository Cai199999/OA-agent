"""LangGraph 生成层：抽取 → 规则校验 → 追问/定稿。

真实交互一次只跑到“追问”或“定稿”；评测时由 R2 模拟器补充答案后再次调用。
"""

from __future__ import annotations

from dataclasses import replace
from typing import TypedDict

from langgraph.graph import END, StateGraph

from flow_agent.domain.leave.rules import validate_leave
from flow_agent.domain.leave.schema import LeaveDraft, ValidationReport
from flow_agent.eval.dataset import LeaveCase
from flow_agent.extraction.leave import LeaveExtractor, Prediction
from flow_agent.generation.clarify import Question, blocking_fields, questions_for


class LeaveState(TypedDict, total=False):
    case: LeaveCase
    rounds: int
    prediction: Prediction
    report: ValidationReport
    questions: list[Question]
    needs_user_input: bool
    final_submittable: bool


class LeaveGraph:
    """编译后的请假状态机。"""

    def __init__(self, extractor: LeaveExtractor, max_rounds: int = 3) -> None:
        self.extractor = extractor
        self.max_rounds = max_rounds
        self._graph = self._build()

    def _build(self):
        graph = StateGraph(LeaveState)
        graph.add_node("extract", self._extract)
        graph.add_node("validate", self._validate)
        graph.add_node("ask", self._ask)
        graph.add_node("finalize", self._finalize)
        graph.set_entry_point("extract")
        graph.add_edge("extract", "validate")
        graph.add_conditional_edges(
            "validate",
            self._route,
            {"ask": "ask", "finalize": "finalize"},
        )
        graph.add_edge("ask", END)
        graph.add_edge("finalize", END)
        return graph.compile()

    def _extract(self, state: LeaveState) -> dict:
        return {"prediction": self.extractor.extract(state["case"])}

    def _validate(self, state: LeaveState) -> dict:
        draft = LeaveDraft(**state["prediction"].fields)
        report = validate_leave(draft, state["case"].context)
        missing = blocking_fields(report, draft) if report.blocking else []
        prediction = replace(state["prediction"], missing_fields=missing)
        questions = questions_for(report, draft) if report.blocking else []
        return {"report": report, "questions": questions, "prediction": prediction}

    def _route(self, state: LeaveState) -> str:
        if state["report"].submittable:
            return "finalize"
        if state.get("questions") and state.get("rounds", 0) < self.max_rounds:
            return "ask"
        return "finalize"

    def _ask(self, state: LeaveState) -> dict:
        return {"needs_user_input": True}

    def _finalize(self, state: LeaveState) -> dict:
        return {
            "needs_user_input": False,
            "final_submittable": state["report"].submittable,
        }

    def run(self, case: LeaveCase, rounds: int = 0) -> LeaveState:
        return self._graph.invoke({"case": case, "rounds": rounds})
