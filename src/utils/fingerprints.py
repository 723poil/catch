"""JSON 값의 안정적인 해시를 계산한다."""

import hashlib
import json


def fingerprint(value: object) -> str:
    """객체 키 순서와 무관하게 기존 저장 형식과 동일한 해시를 계산한다."""
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
