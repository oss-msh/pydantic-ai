from pydantic import BaseModel, Field
from pydantic_ai import Agent

from core.base_agent import BaseAgent

from . import cache

_INSTRUCTIONS = (
    'You are a FAQ assistant for an open-source study team. '
    'Answer in Korean, concisely (2~4 sentences).'
)


class Answer(BaseModel):
    """LLM 답변의 구조화 출력 계약 — 검증을 통과한 것만 캐시(JSON)에 적재된다"""

    answer: str = Field(description='질문에 대한 한국어 답변 (2~4문장)')
    tags: list[str] = Field(
        default_factory=list, max_length=3, description='주제 태그 (예: git, venv)'
    )


class QaCachier(BaseAgent):
    """같은 질문엔 두 번 돈 내지 않는 팀 FAQ 캐시 봇.

    질문이 오면 LLM 호출 전에 로컬 JSON 캐시부터 조회한다:
    - 히트 → 저장된 답을 즉시 반환 (LLM 호출 0회, 토큰 0)
    - 미스 → LLM이 구조화 답변(Answer)을 생성·검증 → 캐시에 적재 → 다음부턴 히트
    """

    def __init__(self, model: str):
        super().__init__(model=model, instructions=_INSTRUCTIONS)
        # 답변을 자유 텍스트가 아니라 검증된 구조(Answer)로 받기 위해 agent를 교체
        self.agent = Agent(model, instructions=_INSTRUCTIONS, output_type=Answer)

    def get_name(self) -> str:
        return 'qa_cachier'

    def run(self, prompt: str) -> str:
        hit = cache.lookup(prompt)
        if hit is not None:
            saved = cache.record_hit(prompt)
            hits_total = hit.get('hits', 0) + 1
            answer = hit['answer']
            return (
                f'⚡ 캐시 히트 — LLM 호출 없이 답변 (토큰 {saved} 절약, 누적 {hits_total}회)\n'
                f'{answer}'
            )

        result = self.agent.run_sync(prompt)
        answer = result.output
        spent = _spent_tokens(result)
        stored = cache.store(prompt, answer.answer, answer.tags, spent)
        status = '→ 캐시 적재 완료' if stored else '(캐시 적재 생략)'
        return (
            f'🌐 캐시 미스 — LLM 호출 (토큰 {spent} 사용) {status}\n'
            f'{answer.answer}'
        )


def _spent_tokens(result) -> int:
    """이번 실행에 쓴 총 토큰 수 (usage가 버전에 따라 속성/메서드일 수 있어 방어적으로)"""
    usage = result.usage() if callable(result.usage) else result.usage
    total = getattr(usage, 'total_tokens', None)
    if total is None:
        input_tokens = getattr(usage, 'input_tokens', 0) or 0
        output_tokens = getattr(usage, 'output_tokens', 0) or 0
        total = input_tokens + output_tokens
    return int(total or 0)
