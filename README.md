# LoL-PatchBot

LoL 패치노트와 OP.GG 요약 지표를 로컬 RAG로 검색해, Slack 스레드에 근거와 출처를 제공하는 슬랙 봇 프로젝트입니다.

## 초기 폴더 구조

```text
miniproject/
├── my_data/             # 실제 데이터 Git 제외
├── my_data_example/     # 제출용 샘플 데이터
├── index_my/            # 생성되는 FAISS 인덱스 Git 제외
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

## 포함된 샘플

- `my_data_example/patch_notes_sample.md`: LoL 패치노트 요약 예시
- `my_data_example/opgg_tier_summary_sample.csv`: 티어·픽률·승률 요약 예시

## 권장 로컬 모델 (VRAM 8GB)

- 생성/도구 모델: `llama3.2:3b` 또는 `gemma3:4b`
- 임베딩 모델: `qwen3-embedding:0.6b`

## 실행 준비

```powershell
cd C:\Users\USER\Desktop\최신인공\20242530정명진\miniproject
pip install -r requirements.txt
copy .env.example .env
ollama pull llama3.2:3b
ollama pull qwen3-embedding:0.6b
```

## 인덱스 빌드

```powershell
python build_my_index.py my_data_example --show
python build_my_index.py --folder my_data_example --show
python build_my_index.py my_data
python build_my_index.py --folder my_data --output index_my
```

## 실행

```powershell
python slack_bot.py --cli
python slack_bot.py --cli --index index_my
python slack_bot.py
```

## RAG + MCP 에이전트

- `mcp_server.py`: 패치노트 분류, 스탯 변화 계산, 로컬 OP.GG 조회 MCP 도구
- `rag_agent.py`: LangGraph 검색 → MCP 도구 호출 → 답변 생성 그래프
- `slack_bot.py`: Slack Socket Mode와 CLI 연동

MCP 서버는 기본 실행 시 stdio로 자동 연결되며 별도의 `--no-mcp` 옵션이 없습니다.

```powershell
python mcp_server.py
python -c "import mcp_server; print(mcp_server.classify_notice_type('26.24 패치노트')); print(mcp_server.calc_stat_change(52,54,'기본 공격 피해량')); print(mcp_server.get_champion_opgg_stats('Ahri'))"
```

Slack 멘션은 원본 메시지의 `thread_ts`를 기준으로 같은 스레드에 답변하며, 답변 하단에 `source`, `title`, `row`, `section` 출처를 표시합니다.

근거 문서에 없는 수치나 티어 변동은 추측하지 않고 `제공된 자료에서 확인되지 않습니다`라고 명시합니다.
