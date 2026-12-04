from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph


class PatchBotState(TypedDict, total=False):
    question: str
    rag_documents: list[Any]
    rag_context: str
    mcp_results: dict[str, Any]
    answer: str


async def call_mcp_tool(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """mcp_server.py stdio 프로세스에 MCP 도구 호출을 전달한다."""
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
    except ImportError as exc:
        return {"error": f"MCP 패키지를 사용할 수 없습니다: {exc}"}

    project_dir = Path(__file__).resolve().parent
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(project_dir / "mcp_server.py")],
        cwd=str(project_dir),
    )

    try:
        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
                for item in result.content:
                    text = getattr(item, "text", None)
                    if text:
                        try:
                            return json.loads(text)
                        except json.JSONDecodeError:
                            return {"text": text}
                return {"text": str(result)}
    except Exception as exc:
        return {"error": f"MCP 도구 호출 실패: {exc}"}


class LoLPatchRAGAgent:
    def __init__(self, store: Any, llm: Any) -> None:
        self.store = store
        self.llm = llm
        self.graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(PatchBotState)
        graph.add_node("retrieve", self.retrieve)
        graph.add_node("mcp", self.run_mcp_tools)
        graph.add_node("generate", self.generate)
        graph.add_edge(START, "retrieve")
        graph.add_edge("retrieve", "mcp")
        graph.add_edge("mcp", "generate")
        graph.add_edge("generate", END)
        return graph.compile()

    async def retrieve(self, state: PatchBotState) -> PatchBotState:
        question = state["question"]
        documents = await asyncio.to_thread(self.store.similarity_search, question, 5)
        context = "\n\n".join(
            f"[출처: {doc.metadata.get('source', 'unknown')} | "
            f"title: {doc.metadata.get('title', '')} | "
            f"row: {doc.metadata.get('row', '')} | "
            f"section: {doc.metadata.get('section', '')}]\n"
            f"{doc.page_content}"
            for doc in documents
        )
        return {"rag_documents": documents, "rag_context": context or "(검색 결과 없음)"}

    async def run_mcp_tools(self, state: PatchBotState) -> PatchBotState:
        question = state["question"]
        results: dict[str, Any] = {
            "notice": await call_mcp_tool("classify_notice_type", {"text": question}),
        }

        numbers = re.findall(r"(?<![\w가-힣])(?:\d+(?:\.\d+)?)", question)
        stat_names = re.findall(r"(피해량|사거리|재사용 대기시간|승률|픽률|밴률|골드|비용)", question)
        if len(numbers) >= 2:
            before_val = float(numbers[-2])
            after_val = float(numbers[-1])
            stat_name = stat_names[-1] if stat_names else "스탯"
            results["stat_change"] = await call_mcp_tool(
                "calc_stat_change",
                {
                    "before_val": before_val,
                    "after_val": after_val,
                    "stat_name": stat_name,
                },
            )

        # CSV에 표시된 챔피언명을 질문에서 탐색해 로컬 OP.GG 지표 도구를 호출한다.
        try:
            import pandas as pd
            candidates: list[str] = []
            for folder in ("my_data", "my_data_example"):
                root = Path(folder)
                if not root.exists():
                    continue
                for csv_path in root.rglob("*.csv"):
                    frame = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
                    if "champion" in frame.columns:
                        candidates.extend(frame["champion"].dropna().astype(str).tolist())

            for champion in candidates:
                aliases = [champion, champion.replace("'", "")] 
                if any(alias.lower() in question.lower() for alias in aliases if alias):
                    results["champion_opgg"] = await call_mcp_tool(
                        "get_champion_opgg_stats",
                        {"champion_name": champion},
                    )
                    break
        except Exception as exc:
            results["champion_opgg_error"] = str(exc)

        return {"mcp_results": results}

    async def generate(self, state: PatchBotState) -> PatchBotState:
        question = state["question"]
        rag_context = state["rag_context"]
        mcp_results = state["mcp_results"]

        prompt = f"""당신은 LoL-PatchBot입니다.
아래 규칙을 반드시 따르세요.

[가드레일]
1. 참고 문서(RAG)와 MCP가 제공한 로컬 데이터에 명시된 내용만 사용하세요.
2. 근거 문서에 없는 챔피언, 수치, 티어, 패치 효과는 추측하지 마세요.
3. 확인되지 않은 내용은 정확히 "제공된 자료에서 확인되지 않습니다"라고 답하세요.
4. 패치 후 실제 티어 변동을 단정하지 말고, OP.GG 지표와 패치 근거를 조합한 "예상 가능성"으로 설명하세요.

[표시 형식]
- 버프나 수치 상승: 🔺 또는 + 와 변경 전 → 변경 후, 변화량/변화율을 표시
- 너프나 수치 하락: 🔻 또는 - 와 변경 전 → 변경 후, 변화량/변화율을 표시
- 티어 설명 예: "상위권을 유지할 가능성", "중·하위권으로 하락 가능성"
- OP.GG 수치는 패치 후 실제 변동이 아니라 질문 시점의 요약 지표임을 명시

[MCP 도구 결과]
{json.dumps(mcp_results, ensure_ascii=False, indent=2)}

[RAG 검색 문서]
{rag_context}

[사용자 질문]
{question}

위 자료를 바탕으로 한국어로 간결하게 답변하세요. 패치노트 요약, 변경 전/후 스탯, OP.GG 예상 변동을 가능한 범위에서 자연스럽게 정리하세요.
"""
        response = await asyncio.to_thread(self.llm.invoke, prompt)
        body = getattr(response, "content", str(response)).strip()
        return {"answer": body}

    async def answer(self, question: str) -> tuple[str, list[Any], dict[str, Any]]:
        result = await self.graph.ainvoke({"question": question})
        return result["answer"], result["rag_documents"], result["mcp_results"]
