from typing import Dict, Iterable, List


class ReviewAgent:
    """合并安排解释和反馈整理；MVP 先提供稳定接口，后续再接入 LLM。"""

    def explain(self, plan_summary: str) -> str:
        return plan_summary

    def summarize_feedback(self, feedback_items: Iterable[Dict[str, str]]) -> List[str]:
        summaries = []
        seen = set()
        for item in feedback_items:
            content = item.get("content", "").strip()
            if content and content not in seen:
                summaries.append(content)
                seen.add(content)
        return summaries
