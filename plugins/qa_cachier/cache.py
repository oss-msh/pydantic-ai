"""질문 정규화와 JSON 캐시 저장소 (순수 파이썬 — LLM 무관)"""

import contextlib
import json
import logging
import os
import tempfile
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

CACHE_FILE = Path(__file__).parent / 'qa_cache.json'


def _empty_cache() -> dict:
    """항상 새 객체를 반환한다 (상수를 공유하면 내부 dict가 오염된다)"""
    return {'version': 1, 'entries': {}}


def normalize_question(text: str) -> str:
    """질문을 캐시 키로 정규화한다.

    조회와 기록이 반드시 같은 규칙을 써야 캐시 히트가 성립한다.
    예: "PR은 어디로 보내나요?" / "pr은 어디로 보내나요"  → "pr은어디로보내나요"
    """
    text = unicodedata.normalize('NFKC', text).lower()
    return ''.join(ch for ch in text if ch.isalnum())


def load_cache() -> dict:
    if not CACHE_FILE.exists():
        return _empty_cache()
    try:
        data = json.loads(CACHE_FILE.read_text(encoding='utf-8'))
    except ValueError:  # JSON 문법 오류 + 인코딩 손상(UnicodeDecodeError) 모두 포함
        _backup_corrupt_file()
        return _empty_cache()
    except OSError:
        logger.warning('캐시 파일을 읽지 못해 빈 캐시로 동작합니다 (%s)', CACHE_FILE)
        return _empty_cache()
    if not isinstance(data, dict) or not isinstance(data.get('entries'), dict):
        _backup_corrupt_file()
        return _empty_cache()
    data.setdefault('version', 1)
    return data


def lookup(question: str) -> dict | None:
    """정규화된 질문이 캐시에 있으면 항목을 반환, 없으면 None"""
    key = normalize_question(question)
    if not key:
        return None
    entry = load_cache()['entries'].get(key)
    # 손으로 편집하다 깨진 항목은 히트시키지 않는다 (없는 셈 치고 재생성)
    if not isinstance(entry, dict) or not isinstance(entry.get('answer'), str):
        return None
    return entry


def store(question: str, answer: str, tags: list[str], tokens_spent: int) -> bool:
    """미스 후 생성된 답변을 캐시에 적재한다. 실제로 적재됐으면 True"""
    key = normalize_question(question)
    if not key:
        return False
    cache = load_cache()
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    cache['entries'][key] = {
        'question': question,
        'answer': answer,
        'tags': tags,
        'tokens_spent': tokens_spent,
        'hits': 0,
        'created_at': now,
    }
    try:
        _save_atomic(cache)
    except OSError:
        logger.warning('캐시 저장 실패 — 이번 답변은 적재되지 않습니다')
        return False
    return True


def record_hit(question: str) -> int:
    """히트 카운트를 올리고, 이번 히트로 절약한 토큰 수를 반환한다.

    통계 기록은 부가 기능이므로 저장에 실패해도 답변 반환을 막지 않는다.
    """
    key = normalize_question(question)
    if not key:
        return 0
    cache = load_cache()
    entry = cache['entries'].get(key)
    if not isinstance(entry, dict):
        return 0
    hits = entry.get('hits')
    entry['hits'] = (hits if isinstance(hits, int) else 0) + 1
    entry['updated_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    try:
        _save_atomic(cache)
    except OSError:
        logger.warning('히트 통계 저장 실패 — 답변은 정상 반환합니다')
    tokens = entry.get('tokens_spent', 0)
    return tokens if isinstance(tokens, int) else 0


def _save_atomic(cache: dict) -> None:
    """임시 파일에 쓴 뒤 rename — 도중에 죽어도 캐시 파일이 깨지지 않는다"""
    fd, tmp_path = tempfile.mkstemp(dir=CACHE_FILE.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
        os.chmod(tmp_path, 0o644)  # mkstemp 기본값(0600)이 캐시 파일에 남지 않도록
        os.replace(tmp_path, CACHE_FILE)
    except BaseException:
        with contextlib.suppress(OSError):  # 뒷정리 실패가 원래 예외를 가리지 않도록
            os.unlink(tmp_path)
        raise


def _backup_corrupt_file() -> None:
    """깨진 캐시 파일을 조용히 덮어쓰지 않고 옆으로 치워 보존한다"""
    backup = CACHE_FILE.with_suffix('.json.corrupt')
    try:
        os.replace(CACHE_FILE, backup)
        logger.warning('캐시 파일이 손상되어 %s 로 보존하고 빈 캐시로 시작합니다', backup)
    except OSError:
        logger.warning('손상된 캐시 파일 보존에 실패했습니다 — 빈 캐시로 시작합니다')
