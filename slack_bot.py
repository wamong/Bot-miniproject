from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Iterable

from dotenv import load_dotenv


def format_diff(value: str, before: str, after: str) -> str:
    try:
        old = float(before)
        new = float(after)
        if new > old:
            return f"🔺 {value}: {before} → {after} (diff +{new - old:g})"
        if new < old:
            return f"🔻 {value}: {before} → {after} (diff {new - old:g})"
    except ValueError:
        pass
    if before == after:
        return f"• {value}: {before} → {after} (변경 없음)"
    return f"• {value}: {before} → {after}"


def format_sources(documents: Iterable) -> str:
    sources: list[str] = []
    seen: set[str] = set()

    for document in documents:
        metadata = getattr(document, "metadata", {})
        source = metadata.get("source") or "unknown"
        title = metadata.get("title")
        row = metadata.get("row")
        section = metadata.get("section")

        location = []
        if title:
            location.append(f"title: {title}")
        if row:
            location.append(f"row: {row}")
        if section:
            location.append(f"section: {section}")

        text = f"• `{source}`" + (f" ({', '.join(location)})" if location else "")
        if text not in seen:
            seen.add(text)
            sources.append(text)

    if not sources:
        return "• 로컬 검색 결과가 없어 출처를 확인할 수 없습니다."
    return "\n".join(sources)


def strip_mentions(text: str) -> str:
    return re.sub(r"<@[A-Z0-9]+>", "", text).strip()


class PatchBot:
    def __init__(self, index_path: str | None = None) -> None:
        load_dotenv()
        self.index_path = index_path or os.getenv("BOT_INDEX", "index_my")
        self.ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        self.gen_model = os.getenv("GEN_MODEL", "llama3.2:3b")
        self.embed_model = os.getenv("EMBED_MODEL", "qwen3-embedding:0.6b")

        if not Path(self.index_path).exists():
            raise RuntimeError(
                f"인덱스 폴더가 없습니다: {self.index_path}. 먼저 python build_my_index.py를 실행하세요."
            )

        try:
            from langchain_community.vectorstores import FAISS
            from langchain_ollama import ChatOllama, OllamaEmbeddings
        except ImportError as exc:
            raise RuntimeError("requirements.txt의 패키지를 설치한 뒤 실행해 주세요.") from exc

        embeddings = OllamaEmbeddings(model=self.embed_model, base_url=self.ollama_base_url)
        self.store = FAISS.load_local(
            self.index_path,
            embeddings,
            allow_dangerous_deserialization=True,
        )
        self.llm = ChatOllama(
            model=self.gen_model,
            base_url=self.ollama_base_url,
            temperature=0.1,
        )

        try:
            from rag_agent import LoLPatchRAGAgent

            self.agent = LoLPatchRAGAgent(self.store, self.llm)
            self.mcp_enabled = True
        except ImportError:
            self.agent = None
            self.mcp_enabled = False

    def answer(self, question: str) -> tuple[str, list]:
        question = strip_mentions(question)
        if not question:
            return "질문 내용을 입력해 주세요.", []

        if self.agent is not None:
            import asyncio

            body, results, _ = asyncio.run(self.agent.answer(question))
        else:
            results = self.store.similarity_search(question, k=5)
            context = "\n\n".join(
                f"[출처: {doc.metadata.get('source', 'unknown')} | "
                f"title: {doc.metadata.get('title', '')} | "
                f"row: {doc.metadata.get('row', '')}]\n{doc.page_content}"
                for doc in results
            )
            prompt = f"""당신은 LoL-PatchBot입니다.
근거 문서에 없는 내용은 추측하지 말고 "제공된 자료에서 확인되지 않습니다"라고 답하세요.
OP.GG 지표는 질문 시점의 요약 지표이며 패치 후 실제 변동이 아닙니다.
버프는 🔺 또는 +, 너프는 🔻 또는 -를 사용하고 변경 전 → 변경 후를 표시하세요.

참고 문서:
{context}

질문:
{question}
"""
            response = self.llm.invoke(prompt)
            body = getattr(response, "content", str(response)).strip()

        sources = format_sources(results)
        answer = f"{body}\n\n*📚 참고 출처*\n{sources}"
        return answer, results


def run_cli(index_path: str | None = None) -> None:
    print("LoL-PatchBot CLI 테스트 모드 (종료: exit 또는 quit)")
    bot = PatchBot(index_path)

    while True:
        try:
            question = input("\n질문> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n종료합니다.")
            break

        if question.lower() in {"exit", "quit", "종료"}:
            print("종료합니다.")
            break
        if not question:
            continue

        answer, _ = bot.answer(question)
        print("\n" + answer)


def run_socket_mode() -> None:
    try:
        from slack_bolt import App
        from slack_bolt.adapter.socket_mode import SocketModeHandler
    except ImportError as exc:
        raise RuntimeError("slack-bolt 패키지를 설치한 뒤 실행해 주세요.") from exc

    load_dotenv()
    bot_token = os.getenv("SLACK_BOT_TOKEN")
    app_token = os.getenv("SLACK_APP_TOKEN")
    if not bot_token or not app_token:
        raise RuntimeError(".env에 SLACK_BOT_TOKEN과 SLACK_APP_TOKEN을 설정해 주세요.")

    app = App(token=bot_token)
    patch_bot = PatchBot()

    @app.event("app_mention")
    def handle_app_mention(event, say, logger):
        text = event.get("text", "")
        parent_ts = event.get("thread_ts") or event.get("ts")
        logger.info("mention received: %s thread_ts=%s", text, parent_ts)

        try:
            answer, _ = patch_bot.answer(text)
            say(text=answer, thread_ts=parent_ts)
        except Exception as exc:
            logger.exception("응답 생성 실패")
            say(text=f"답변 생성 중 오류가 발생했습니다: {exc}", thread_ts=parent_ts)

    print("LoL-PatchBot Socket Mode 시작")
    SocketModeHandler(app, app_token).start()


def main() -> None:
    if "--cli" in sys.argv:
        index_arg = None
        if "--index" in sys.argv:
            index_position = sys.argv.index("--index")
            if index_position + 1 < len(sys.argv):
                index_arg = sys.argv[index_position + 1]
        run_cli(index_arg)
        return

    run_socket_mode()


if __name__ == "__main__":
    main()
