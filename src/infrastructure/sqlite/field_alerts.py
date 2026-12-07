"""이전 스냅샷 알림의 발송 가능 상태를 검증한다."""

import json

from src.domain.work_dates import canonical_identity


def field_alert_current(row: dict[str, object], user: str | None) -> bool:
    """발송 직전 현재 자료와 값이 규칙 발동 때와 같은지 확인한다."""
    if row["current_availability"] != "present" or row["current_mapping"] != row["field_mapping"]:
        return False
    payload = row["current_payload"]
    if not isinstance(payload, str):
        return False
    value: object = json.loads(payload)
    if not isinstance(value, dict) or value.get("cancelled") is True:
        return False
    digests = value.get("alert_values")
    if not isinstance(digests, dict) or digests.get(row["field_id"]) != row["field_hash"]:
        return False
    if row["field_person_scoped"] == 0:
        return True
    if user is None:
        return False
    identity = canonical_identity(user)
    for role in ("assignee_ids", "participant_ids", "person_ids"):
        people = value.get(role)
        if isinstance(people, list):
            return any(
                isinstance(person, str) and canonical_identity(person) == identity
                for person in people
            )
    return False
