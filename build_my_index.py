from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Iterable

import pandas as pd
from dotenv import load_dotenv

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter


SUPPORTED_EXTENSIONS = {".md", ".txt", ".csv"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="LoL-PatchBot 로컬 RAG 인덱스 빌더")
    parser.add_argument("folder", nargs="?", default=None, help="데이터 폴더 (예: my_data)")
    parser.add_argument("--folder", dest="folder_option", default=None, help="데이터 폴더명")
    parser.add_argument("--output", default="index_my", help="FAISS 인덱스 출력 폴더")
    parser.add_argument("--embed-model", default=None, help="Ollama 임베딩 모델")
    parser.add_argument("--show", action="store_true", help="인덱스를 저장하지 않고 청크 정보를 출력")
    return parser.parse_args()


def _display_source(folder: Path, file: Path) -> str:
    try:
        return file.relative_to(folder).as_posix()
    except ValueError:
        return file.name


def _title_from_text(text: str, fallback: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#"):
            return line.lstrip("# ").strip() or fallback
    return fallback


def load_text_file(file: Path, folder: Path) -> list[Document]:
    text = file.read_text(encoding="utf-8")
    title = _title_from_text(text, file.stem)
    return [
        Document(
            page_content=text,
            metadata={
                "source": _display_source(folder, file),
                "title": title,
                "section": "",
                "kind": "document" if file.suffix.lower() != ".csv" else "text",
            },
        )
    ]


def load_csv_file(file: Path, folder: Path) -> list[Document]:
    frame = pd.read_csv(file, dtype=str, keep_default_na=False)
    documents: list[Document] = []

    for index, row in frame.iterrows():
        fields = {str(key).strip(): str(value).strip() for key, value in row.items()}
        title = fields.get("source_title") or fields.get("title") or file.stem

        page_parts = []
        for key, value in fields.items():
            if value:
                page_parts.append(f"{key}: {value}")

        metadata = {
            "source": _display_source(folder, file),
            "title": title,
            "row": index + 2,
            "section": fields.get("champion") or fields.get("section") or "CSV Row",
            "kind": "csv",
        }
        documents.append(
            Document(
                page_content="\n".join(page_parts),
                metadata=metadata,
            )
        )

    return documents


def load_documents(folder: Path) -> list[Document]:
    documents: list[Document] = []
    files = sorted(
        (file for file in folder.rglob("*") if file.is_file() and file.suffix.lower() in SUPPORTED_EXTENSIONS),
        key=lambda item: item.as_posix().lower(),
    )
    if not files:
        raise FileNotFoundError(f"지원 파일(.md/.txt/.csv)이 없습니다: {folder}")

    for file in files:
        if file.suffix.lower() == ".csv":
            documents.extend(load_csv_file(file, folder))
        else:
            documents.extend(load_text_file(file, folder))

    return documents


def split_documents(documents: Iterable[Document]) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=800,
        chunk_overlap=120,
        separators=["\n## ", "\n### ", "\n", " ", ""],
    )

    chunks = splitter.split_documents(list(documents))

    for chunk_number, chunk in enumerate(chunks, start=1):
        metadata = dict(chunk.metadata)
        metadata["chunk"] = chunk_number

        if metadata.get("kind") != "csv":
            heading = ""
            for line in chunk.page_content.splitlines():
                stripped = line.strip()
                if stripped.startswith("## "):
                    heading = stripped.lstrip("# ").strip()
                    break
                if stripped.startswith("### "):
                    heading = stripped.lstrip("# ").strip()
                    break
            if heading:
                metadata["section"] = heading

        chunk.metadata = metadata

    return chunks


def print_show(folder: Path, documents: list[Document], chunks: list[Document]) -> None:
    files = sorted({doc.metadata["source"] for doc in documents})
    lengths = [len(chunk.page_content) for chunk in chunks]

    print("\n[LoL-PatchBot 인덱스 미리보기]")
    print(f"데이터 폴더: {folder}")
    print(f"파일 수: {len(files)}")
    print(f"로드 Document 수: {len(documents)}")
    print(f"총 청크 수: {len(chunks)}")
    print(f"평균 청크 길이: {sum(lengths) / len(lengths):.1f}자" if lengths else "평균 청크 길이: 0자")
    print(f"최대 청크 길이: {max(lengths)}자" if lengths else "최대 청크 길이: 0자")

    documents_by_source: dict[str, int] = {}
    for doc in documents:
        source = doc.metadata.get("source", "")
        documents_by_source[source] = documents_by_source.get(source, 0) + 1

    print("\n[파일별 Document 수]")
    for source in files:
        print(f"- {source}: {documents_by_source[source]}개")

    print("\n[청크 목록]")
    for index, chunk in enumerate(chunks, start=1):
        preview = " ".join(chunk.page_content.split())
        if len(preview) > 180:
            preview = preview[:180] + "..."
        metadata = chunk.metadata
        metadata_text = " | ".join(
            f"{key}={value}" for key, value in metadata.items() if value not in (None, "")
        )
        print(f"{index:03d}. metadata: {{{metadata_text}}}")
        print(f"     preview: {preview}")


def build_index(folder: Path, output: Path, embed_model: str) -> tuple[int, int]:
    try:
        from langchain_ollama import OllamaEmbeddings
        from langchain_community.vectorstores import FAISS
    except ImportError as exc:
        raise RuntimeError("필수 패키지가 없습니다. requirements.txt를 설치해 주세요.") from exc

    documents = load_documents(folder)
    chunks = split_documents(documents)
    embeddings = OllamaEmbeddings(model=embed_model, base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))

    vector_store = FAISS.from_documents(chunks, embeddings)
    output.mkdir(parents=True, exist_ok=True)
    vector_store.save_local(str(output))
    print(f"인덱스 생성 완료: {output} ({len(chunks)} chunks)")
    return len(documents), len(chunks)


def main() -> None:
    load_dotenv()
    args = parse_args()
    folder_name = args.folder_option or args.folder or "my_data"
    folder = Path(folder_name)
    output = Path(args.output)

    if not folder.exists():
        raise SystemExit(f"데이터 폴더를 찾을 수 없습니다: {folder}")

    documents = load_documents(folder)
    chunks = split_documents(documents)

    if args.show:
        print_show(folder, documents, chunks)
        return

    embed_model = args.embed_model or os.getenv("EMBED_MODEL", "qwen3-embedding:0.6b")
    build_index(folder, output, embed_model)


if __name__ == "__main__":
    main()
