"""JSON 값의 타입을 검증한다."""


def json_object(value: object) -> dict[str, object]:
    """외부 JSON의 문자열 키를 검사한 뒤 object 값으로 좁힌다."""
    if not isinstance(value, dict):
        raise ValueError
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise ValueError
        result[key] = item
    return result


def text(value: object) -> str:
    """표시 문자열의 암묵적 변환을 금지한다."""
    if not isinstance(value, str):
        raise ValueError
    return value


def integer(value: object) -> int:
    """bool과 숫자 문자열을 개수나 버전으로 취급하지 않는다."""
    if type(value) is not int or value < 0:
        raise ValueError
    return value


def boolean(value: object) -> bool:
    """외부 상태값은 실제 bool만 허용한다."""
    if type(value) is not bool:
        raise ValueError
    return value
