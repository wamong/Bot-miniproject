# LoL-PatchBot

LoL 패치노트와 OP.GG 요약 지표를 로컬 RAG로 검색해, Slack 스레드에 근거와 출처를 제공하는 슬랙 봇 프로젝트입니다.

## 초기 폴더 구조

```text
miniproject/
├── my_data/             # 실제 데이터 (Git 제외)
├── my_data_example/     # 제출용 샘플 데이터
├── index_my/            # 생성되는 FAISS 인덱스 (Git 제외)
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

## 현재 포함된 샘플

- `my_data_example/patch_notes_sample.md`: LoL 패치노트 요약 예시
- `my_data_example/opgg_tier_summary_sample.csv`: 티어·픽률·승률 요약 예시

## 권장 로컬 모델 (VRAM 8GB 가정)

- 생성/도구 모델: `llama3.2:3b` 또는 `gemma3:4b`
- 임베딩 모델: `qwen3-embedding:0.6b`
- Ollama를 통해 로컬 실행하며 실제 사용 전 `.env`를 설정합니다.

## 다음 구현 단계

1. 샘플 데이터를 `my_data/`로 복사하거나 실제 로컬 데이터로 교체
2. Markdown/Text/CSV 로더 구현
3. Ollama 임베딩과 FAISS 인덱싱 구현
4. MCP 검색 도구 구현 및 Slack Bolt 앱 연동
5. `thread_ts`를 사용해 같은 스레드로 응답

실제 패치노트와 OP.GG 지표는 출처와 수집 시점을 명시해 로컬에 보관하세요.

## 구현 파일

- `build_my_index.py`: md/txt/csv 로드, 청크 분할, Ollama 임베딩, FAISS 인덱스 생성 및 `--show` 미리보기
- `slack_bot.py`: Slack Socket Mode 멘션 응답 및 터미널 CLI 테스트
- `mcp_server.py`: MCP 서버 및 도구
- `rag_agent.py`: RAG 에이전트

## 실행 준비

```powershell
cd C:\Users\USER\Desktop\최신인공\20242530정명진\miniproject
pip install -r requirements.txt
copy .env.example .env
```

`.env`에 Slack 토큰과 Ollama 설정을 입력합니다. 기본 실행 기준으로 Ollama 모델은 다음을 권장합니다.

```powershell
ollama pull llama3.2:3b
ollama pull qwen3-embedding:0.6b
```

## 인덱스 빌드

샘플 폴더 미리보기만 확인:

```powershell
python build_my_index.py my_data_example --show
python build_my_index.py --folder my_data_example --show
```

실제 `my_data/`에서 인덱스 생성:

```powershell
python build_my_index.py my_data
python build_my_index.py --folder my_data --output index_my
python build_my_index.py my_data_example --embed-model qwen3-embedding:0.6b --output index_my
```

`--show`는 인덱스를 저장하지 않고 파일별 Document 수, 전체 청크 수, 길이 통계와 청크 메타데이터를 출력합니다.

## 터미널 단독 테스트

```powershell
python slack_bot.py --cli
python slack_bot.py --cli --index index_my
```

종료하려면 `exit`, `quit` 또는 `종료`를 입력합니다.

## Slack Socket Mode 실행

```powershell
python slack_bot.py
```

Slack 앱에 다음 설정이 필요합니다.

- Socket Mode 활성화
- `connections:write` 권한
- Event Subscriptions의 `app_mention` 이벤트 추가
- Bot Token Scope: `app_mentions:read`, `chat:write`

멘션에 포함된 원본 메시지의 `thread_ts`를 기준으로 같은 스레드에 답변하며, 답변 끝에 `source`, `title`, `row`, `section` 출처를 표시합니다.

## RAG + MCP 에이전트

추가 구현 파일:

- `mcp_server.py`: MCP 서버 및 `@mcp.tool()` 도구 3개
- `rag_agent.py`: LangGraph 기반 검색 → MCP 도구 호출 → 답변 생성 그래프
- `slack_bot.py`: CLI와 Slack에서 공통으로 LangGraph 에이전트 호출

`mcp_server.py`의 MCP 도구:

- `classify_notice_type(text)`: 패치노트/일반 공지 판별 및 버전·날짜 추출
- `calc_stat_change(before_val, after_val, stat_name)`: 변화량, 변화율, 버프/너프 방향 계산
- `get_champion_opgg_stats(champion_name)`: 로컬 OP.GG CSV에서 챔피언 지표 조회

MCP 서버는 기본 실행부터 stdio로 자동 연결되므로 별도의 `--no-mcp` 옵션이 없습니다.

MCP 도구 단독 실행:

```powershell
python mcp_server.py
```

도구를 직접 호출하는 테스트:

```powershell
python -c "import mcp_server; print(mcp_server.classify_notice_type('26.24 패치노트')); print(mcp_server.calc_stat_change(52,54,'기본 공격 피해량')); print(mcp_server.get_champion_opgg_stats('Ahri'))"
```

CLI 에이전트 실행:

```powershell
python slack_bot.py --cli
python slack_bot.py --cli --index index_my
```

Slack 실행:

```powershell
python slack_bot.py
```

답변 생성 시 RAG 검색 결과와 MCP 도구 결과를 함께 사용합니다. 근거가 없는 수치나 티어 변동은 추측하지 않고 "제공된 자료에서 확인되지 않습니다"라고 명시합니다.
