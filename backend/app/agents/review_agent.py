"""B-owned review helpers. Callable classes only; no HTTP surface."""
from __future__ import annotations

from typing import Any, Dict, Iterable, List

MAX_INTERPRETATION_LENGTH = 4000


class ReviewAgent:
    """Explain plans, merge feedback into traceable items, interpret consensus.

    The two legacy methods are kept for compatibility with the pre-C skeleton.
    Outputs that reference member opinions stay server-side; nothing here is
    serialised into an HTTP response by B.
    """

    def explain(self, plan_summary: str) -> str:
        return plan_summary

    def summarize_feedback(self, feedback_items: Iterable[Dict[str, str]]) -> List[str]:
        summaries: List[str] = []
        seen = set()
        for item in feedback_items:
            content = item.get("content", "").strip()
            if content and content not in seen:
                summaries.append(content)
                seen.add(content)
        return summaries

    def explain_plan(self, plan: Any) -> dict:
        """Structured, human-readable explanation of a complete Plan."""
        data = plan.model_dump() if hasattr(plan, "model_dump") else dict(plan)
        days = []
        for day in data.get("days", []):
            nodes = day.get("nodes", [])
            days.append({
                "day": day.get("day"),
                "city": day.get("city"),
                "theme": day.get("theme"),
                "node_count": len(nodes),
                "cost_per_member_cny": round(sum(float(node.get("estimated_cost") or 0) for node in nodes), 2),
                "time_range": [nodes[0].get("start_time"), nodes[-1].get("end_time")] if nodes else None,
                "node_titles": [node.get("title") for node in nodes],
            })
        return {
            "name": data.get("name"),
            "pace": data.get("pace"),
            "summary": data.get("summary"),
            "estimated_cost_per_member_cny": data.get("estimated_cost_per_member"),
            "days": days,
            "warnings": list(data.get("warnings") or []),
        }

    def merge_feedback(self, feedback_items: Iterable[Any]) -> List[dict]:
        """Merge change requests into items that still point at the original opinion."""
        items: List[dict] = []
        for index, item in enumerate(feedback_items, start=1):
            data = item.model_dump() if hasattr(item, "model_dump") else dict(item)
            if data.get("decision") != "needs_changes":
                continue
            content = (data.get("content") or "").strip()
            if not content:
                continue
            items.append({
                "key": f"change-{index}",
                "source_user_id": data.get("user_id"),
                "source_version": data.get("version"),
                "source_node_id": data.get("node_id"),
                "original_text": content,
                "status": "pending",
            })
        return items

    def interpret_consensus(self, question: Any, content: str) -> str:
        """Shareable interpretation for the organizer; never relaxes hard constraints."""
        data = question.model_dump() if hasattr(question, "model_dump") else dict(question or {})
        text = (content or "").strip()
        if not text:
            raise ValueError("协商结论不能为空")
        lines = [
            "【协商结论解读（待发起人确认）】",
            f"待决策事项：{data.get('question', '（未提供）')}",
            f"可选方向：{'、'.join(data.get('options') or []) or '（未提供）'}",
            f"发起人提交的群聊结论：{text[:1000]}",
            "解读：以上结论按原文记录，未自动修改任何成员的硬约束（预算、必去/避开地点、可参与时间）。",
            "如需放宽硬约束，须由 A/B/C 追加结构化、可确认的约束变更契约后再处理。",
        ]
        return "\n".join(lines)[:MAX_INTERPRETATION_LENGTH]
