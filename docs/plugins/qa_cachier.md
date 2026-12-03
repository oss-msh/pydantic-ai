# qa_cachier

같은 질문에 LLM을 두 번 호출하지 않는 팀 FAQ 캐시 봇입니다. 질문이 들어오면 LLM을 부르기 **전에** 로컬 JSON 캐시부터 조회해서, 이미 답한 질문이면 **토큰 0으로 즉시** 답하고, 처음 보는 질문일 때만 LLM을 호출해 검증된 구조화 답변을 캐시에 적재합니다. 업계에서 response caching / cache-aside 패턴이라 부르는 방식을 스터디 규모로 구현했습니다.

- **기여자**: [Pakkoc](https://github.com/Pakkoc)
- **역할**: 질문 정규화 → 캐시 조회(히트 시 LLM 호출 0회, 절약 토큰 집계) → 미스 시에만 구조화 답변(answer/tags) 생성·검증 후 캐시 적재
- **실행**: `python main.py qa_cachier "질문"`

```bash
python main.py qa_cachier "venv가 뭔가요?"

# 패키지 단독 실행 (프로젝트 루트에서)
python -m plugins.qa_cachier "venv가 뭔가요?"
```

## 동작 원리

```
질문 입력
  │
  ├─ ① 정규화: NFKC → 소문자 → 영숫자·한글만 남김
  │     "PR은 어디로 보내나요?" ≒ "pr은  어디로 보내나요!!" → 같은 키
  │
  ├─ ② 캐시 조회 (plugins/qa_cachier/qa_cache.json)
  │     ├─ 히트 → 저장된 답 즉시 반환. LLM 호출 0회 ⚡
  │     │         (절약 토큰·누적 히트 횟수 표시)
  │     └─ 미스 → ③ LLM 호출 (여기서만 토큰 소모)
  │                  답변은 Pydantic 모델(Answer)로 검증
  │                  → 통과한 것만 캐시에 적재 → 다음부턴 히트
  └─ 답변 출력
```

핵심 원칙은 두 가지입니다.

1. **캐시 조회가 LLM 호출보다 앞** — 순서가 반대면 이미 돈을 낸 뒤라 절약이 안 됩니다.
2. **파이썬이 공짜로 할 수 있는 일(정규화·조회·저장)은 LLM에 시키지 않는다.**

## 데모 — 같은 질문 2번

```
$ python main.py qa_cachier "venv가 뭔가요?"
[System] 플러그인: qa_cachier | 모델: openai:gpt-4o-mini
[Agent] 🌐 캐시 미스 — LLM 호출 (토큰 212 사용) → 캐시 적재 완료
venv는 Python에서 가상 환경을 만드는 도구입니다. 이를 통해 프로젝트별로 독립적인
패키지와 종속성을 관리할 수 있습니다. ...

$ python main.py qa_cachier "venv가 뭔가요?"
[System] 플러그인: qa_cachier | 모델: openai:gpt-4o-mini
[Agent] ⚡ 캐시 히트 — LLM 호출 없이 답변 (토큰 212 절약, 누적 1회)
venv는 Python에서 가상 환경을 만드는 도구입니다. ...
```

## 출력 형식

미스 시 LLM 답변은 자유 텍스트가 아니라 아래 모델로 검증받습니다. 검증에 실패하면 pydantic-ai가 자동으로 재시도시키므로, 캐시에는 형식이 보장된 답변만 쌓입니다.

```python
class Answer(BaseModel):
    answer: str                    # 한국어 답변 (2~4문장)
    tags: list[str]                # 주제 태그 (최대 3개, 예: git, venv)
```

캐시 파일(`plugins/qa_cachier/qa_cache.json`)에는 항목별로 원 질문, 답변, 태그, 생성에 든 토큰 수, 히트 횟수가 기록됩니다. 이 파일은 개인 데이터라 폴더 내 `.gitignore`로 커밋에서 제외되며, 각자 사용하면서 자기만의 캐시가 쌓입니다.

```json
{
  "version": 1,
  "entries": {
    "venv가뭔가요": {
      "question": "venv가 뭔가요?",
      "answer": "venv는 Python에서 가상 환경을 만드는 도구입니다. ...",
      "tags": ["python", "venv"],
      "tokens_spent": 212,
      "hits": 1,
      "created_at": "2026-08-11T15:58:03+00:00"
    }
  }
}
```

## 구현에서 신경 쓴 것

- **원자적 저장**: 임시 파일에 쓴 뒤 rename — 저장 도중 프로세스가 죽어도 캐시가 깨지지 않습니다.
- **손상 복구**: 캐시 파일이 깨져 있으면 `.corrupt`로 보존해 두고 빈 캐시로 재시작합니다 (데이터 조용히 유실 방지).
- **부가 기능이 본 기능을 못 죽이게**: 히트 통계 저장에 실패해도 답변 반환은 정상 동작합니다.

## 한계 (알고 있는 것)

- **정확 일치 매칭**: 정규화로 표기 차이는 흡수하지만, 어순이 바뀌거나 오타가 있으면 미스입니다. 유사도(임베딩) 매칭은 v2 과제로 남겼습니다.
- **답이 낡을 수 있음**: 캐시된 답의 근거가 바뀌면 옛 답이 계속 나갑니다. `qa_cache.json`에서 해당 항목을 지우면 다음 질문 때 재생성됩니다.
- **단일 프로세스 가정**: 1인 CLI 용도라 동시 실행 경합은 대응하지 않았습니다.
