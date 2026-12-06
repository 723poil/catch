"""등록 페이지 하위에서 본인 멘션과 사람 속성에 연결된 페이지를 관측한다."""

import asyncio
import hashlib
import json
import random
from urllib.parse import quote, unquote, urlencode

from src.application.notion_watch import (
    BODY_MENTION,
    COMMENT_MENTION,
    PAGE_UPDATE,
    PROPERTY_MENTION,
    TABLE_MENTION,
    WatchEvent,
    WatchProperty,
)
from src.infrastructure.notion.errors import SourceError
from src.infrastructure.notion.read_api import NotionReadApi
from src.infrastructure.notion.source import needs_property_fetch
from src.infrastructure.notion.values import array, record, text


def _segment(identifier: str) -> str:
    """외부 ID가 상위 API 경로를 가리키지 않도록 한 경로 조각으로 만든다."""
    if identifier in {"", ".", ".."}:
        raise SourceError("invalid_response")
    return quote(identifier, safe="")


def _object(raw: object, kind: str) -> dict[str, object]:
    """예상한 종류의 객체만 관측에 반영한다."""
    value = record(raw)
    if value.get("object") != kind:
        raise SourceError("invalid_response")
    return value


class WatchReadApi(NotionReadApi):
    """긴 페이지에서 제한에 걸린 요청은 현재 커서에서 이어 간다."""

    async def request(self, path: str, body: dict[str, object] | None) -> dict[str, object]:
        """서버가 지정한 시간과 지수 대기를 지키며 세 번까지 재시도한다."""
        attempt = 0
        while True:
            try:
                return await super().request(path, body)
            except SourceError as error:
                if error.code != "rate_limited" or attempt >= 3:
                    raise
                delay = max(error.retry_after or 0, 2**attempt)
                await asyncio.sleep(delay + random.uniform(0, 0.25))
                attempt += 1


def _excerpt(body: str, offset: int) -> str:
    """멘션 위치를 중심으로 최대 180자의 문맥만 알림에 남긴다."""
    start = max(0, min(offset - 65, len(body) - 178))
    end = min(len(body), start + 178)
    return ("…" if start else "") + body[start:end].strip() + ("…" if end < len(body) else "")


def _short(value: str, limit: int = 60) -> str:
    """알림에 붙이는 표시값을 한 줄로 제한한다."""
    line = " ".join(value.split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _property_hint(name: str, prop: dict[str, object]) -> WatchProperty | None:
    """실제 값만 해시하고 알림에 사용할 현재 표시값을 짧게 만든다."""
    kind = text(prop.get("type"))
    value = prop.get(kind)
    normalized: object
    display: str
    if kind in {"title", "rich_text"}:
        # 장식이나 서식 변경으로 텍스트 조각이 나뉘어도 같은 내용으로 본다.
        normalized = "".join(text(record(part).get("plain_text")) for part in array(value))
        display = str(normalized)
    elif kind == "people":
        users = [record(item) for item in array(value)]
        normalized = sorted(text(user.get("id")).replace("-", "").lower() for user in users)
        display = ", ".join(
            text(user["name"]) for user in users if isinstance(user.get("name"), str)
        )
        if users and not display:
            display = f"{len(users)}명"
    elif kind in {"status", "select", "multi_select"}:
        if kind == "multi_select":
            options = [record(item) for item in array(value)]
        else:
            options = [] if value is None else [record(value)]
        # 옵션 표시명이나 색상 변경은 행 자체의 선택 변경이 아니다.
        normalized = sorted(text(option.get("id")) for option in options)
        display = ", ".join(text(option.get("name")) for option in options)
    elif kind == "date":
        date = {} if value is None else record(value)
        normalized = [
            text(date[k]) if date.get(k) is not None else None
            for k in ("start", "end", "time_zone")
        ]
        display = " ~ ".join(text(date[k]) for k in ("start", "end") if date.get(k) is not None)
    elif kind == "checkbox":
        if type(value) is not bool:
            raise SourceError("invalid_response")
        normalized = value
        display = "선택됨" if value else "해제됨"
    elif kind == "number":
        if value is not None and type(value) not in (int, float):
            raise SourceError("invalid_response")
        normalized = value
        display = "" if value is None else str(value)
    elif kind in {"url", "email", "phone_number"}:
        normalized = None if value is None else text(value)
        # 주소와 연락처는 링크·알림 미리보기에 원문으로 반복하지 않는다.
        display = "값 변경" if normalized else ""
    else:
        return None
    encoded = json.dumps([kind, normalized], ensure_ascii=False, separators=(",", ":"))
    return WatchProperty(
        key=unquote(text(prop.get("id"))),
        version=hashlib.sha256(encoded.encode()).hexdigest(),
        description=f"{_short(name, 36)}: {_short(display) or '비어 있음'}",
    )


class _Observation:
    """한 번의 순회에서만 방문 목록과 알림 후보를 유지한다."""

    def __init__(self, api: NotionReadApi, user_id: str, *, properties_only: bool = False) -> None:
        """개인 식별자는 Notion UUID 표기 차이만 정규화한다."""
        self.properties_only = properties_only
        self.api = api
        self.user_id = user_id.replace("-", "").lower()
        self.events: dict[str, WatchEvent] = {}
        self.pages: set[str] = set()
        self.sources: set[str] = set()

    def is_user(self, value: object) -> bool:
        """이름이나 이메일이 아닌 사용자 ID로 비교한다."""
        return text(record(value).get("id")).replace("-", "").lower() == self.user_id

    def mentions(
        self, key: str, parts: object, url: str, edited: str, page_title: str, reason: str
    ) -> None:
        """같은 문맥에 있는 본인 멘션의 순번만 키에 넣어 주변 문구 편집을 무시한다."""
        rich = [record(part) for part in array(parts)]
        body = "".join(text(part.get("plain_text")) for part in rich)
        ordinal = 0
        offset = 0
        for part in rich:
            if part.get("type") == "mention":
                mention = record(part.get("mention"))
                if mention.get("type") == "user" and self.is_user(mention.get("user")):
                    ordinal += 1
                    self.events[f"{key}:{ordinal}"] = WatchEvent(
                        version="1",
                        title=reason,
                        body=page_title + "\n" + _excerpt(body, offset),
                        url=url,
                        occurred_at=edited,
                    )

            offset += len(text(part.get("plain_text")))

    async def comments(self, identifier: str, url: str, page_title: str) -> None:
        """블록별 미해결 댓글의 전체 커서를 따라가며 멘션을 수집한다."""
        params = {"block_id": identifier, "page_size": "100"}
        seen: set[str] = set()
        while True:
            payload = _object(
                await self.api.request("/comments?" + urlencode(params), None), "list"
            )
            for raw in array(payload.get("results")):
                comment = _object(raw, "comment")
                cid = text(comment.get("id"))
                self.mentions(
                    f"comment:{cid}",
                    comment.get("rich_text"),
                    url.split("#")[0] + "#" + cid.replace("-", ""),
                    text(comment.get("last_edited_time")),
                    page_title,
                    COMMENT_MENTION,
                )
            if payload.get("has_more") is False:
                return
            cursor = text(payload.get("next_cursor"))
            if payload.get("has_more") is not True or not cursor or cursor in seen:
                raise SourceError("pagination_invalid")
            seen.add(cursor)
            params["start_cursor"] = cursor

    async def source(self, identifier: str) -> None:
        """위키에서 행 대신 반환된 데이터 소스도 같은 범위 안에서 순회한다."""
        if identifier in self.sources:
            return
        self.sources.add(identifier)
        async for raw in self.api.source_pages(identifier):
            entry = record(raw)
            if entry.get("object") == "data_source":
                await self.source(text(entry.get("id")))
            else:
                await self.page(_object(entry, "page"))

    async def database(self, identifier: str) -> None:
        """등록된 표의 데이터 소스를 페이지와 같은 기준으로 확인한다."""
        database = _object(
            await self.api.request(f"/databases/{_segment(identifier)}", None), "database"
        )
        for source in array(database.get("data_sources")):
            await self.source(text(record(source).get("id")))

    async def children(self, parent: str, page_url: str, page_title: str) -> None:
        """실제 자식 블록만 따라가고 외부 페이지 링크는 따라가지 않는다."""
        async for raw in self.api.items(f"/blocks/{_segment(parent)}/children"):
            block = _object(raw, "block")
            bid = text(block.get("id"))
            kind = text(block.get("type"))
            if kind == "child_page":
                child = await self.api.request(f"/pages/{_segment(bid)}", None)
                await self.page(_object(child, "page"))
                continue
            url = page_url + "#" + bid.replace("-", "")
            await self.comments(bid, url, page_title)
            if kind == "child_database":
                await self.database(bid)
                continue
            payload = record(block.get(kind))
            edited = text(block.get("last_edited_time"))
            for field in ("rich_text", "caption"):
                if field in payload:
                    self.mentions(
                        f"block:{bid}:{field}",
                        payload[field],
                        url,
                        edited,
                        page_title,
                        BODY_MENTION,
                    )
            if kind == "table_row":
                for index, cell in enumerate(array(payload.get("cells"))):
                    self.mentions(
                        f"block:{bid}:cell:{index}",
                        cell,
                        url,
                        edited,
                        page_title,
                        TABLE_MENTION,
                    )
            if type(block.get("has_children")) is not bool:
                raise SourceError("invalid_response")
            if block["has_children"]:
                await self.children(bid, page_url, page_title)

    async def page(self, page: dict[str, object]) -> None:
        """속성의 잘린 참조를 보완한 뒤 페이지 전체에서 관련 항목을 찾는다."""
        pid = text(page.get("id"))
        if pid in self.pages:
            return
        self.pages.add(pid)
        url = text(page.get("url"))
        edited = text(page.get("last_edited_time"))
        assigned = False
        title = "제목 없음"
        properties = [(name, record(raw)) for name, raw in record(page.get("properties")).items()]
        # 다른 속성의 알림에도 제목을 붙일 수 있도록 제목 속성부터 읽는다.
        for _, prop in sorted(properties, key=lambda entry: entry[1].get("type") != "title"):
            kind = text(prop.get("type"))
            if kind not in {"title", "rich_text", "people"}:
                continue
            prop_id = unquote(text(prop.get("id")))
            values = array(prop.get(kind))
            if needs_property_fetch(prop, kind):
                values = []
                path = f"/pages/{_segment(pid)}/properties/{_segment(prop_id)}"
                async for raw_item in self.api.items(path):
                    item = _object(raw_item, "property_item")
                    if item.get("type") != kind:
                        raise SourceError("invalid_response")
                    values.append(item.get(kind))
                prop[kind] = values
            if kind == "people":
                assigned |= any(self.is_user(user) for user in values)
            else:
                if kind == "title":
                    full_title = "".join(text(record(part).get("plain_text")) for part in values)
                    title = _excerpt(full_title, 0) or "제목 없음"
                self.mentions(
                    f"property:{pid}:{prop_id}",
                    values,
                    url,
                    edited,
                    title,
                    PROPERTY_MENTION,
                )
        if assigned:
            self.events[f"assigned:{pid}"] = WatchEvent(
                version=edited,
                title=PAGE_UPDATE,
                body=title,
                url=url,
                occurred_at=edited,
                properties=tuple(
                    hint
                    for name, prop in properties
                    if (hint := _property_hint(name, prop)) is not None
                ),
            )
        # 빠른 확인에서는 행 속성만 확정하고 본문과 댓글은 전체 순회가 맡는다.
        if self.properties_only:
            return
        await self.comments(pid, url, title)
        await self.children(pid, url, title)


async def observe(
    api: NotionReadApi,
    user_id: str,
    page_id: str,
    *,
    properties_only: bool = False,
) -> dict[str, WatchEvent]:
    """선택한 범위의 조회가 모두 성공한 뒤에만 관측 결과를 반환한다."""
    snapshot = _Observation(api, user_id, properties_only=properties_only)
    try:
        root = await api.request(f"/pages/{_segment(page_id)}", None)
    except SourceError as error:
        # 이전에 연결한 표의 URL도 페이지와 같은 형식의 ID를 사용한다.
        if error.code not in {"not_found", "request_invalid"}:
            raise
        await snapshot.database(page_id)
    else:
        await snapshot.page(_object(root, "page"))
    return snapshot.events
