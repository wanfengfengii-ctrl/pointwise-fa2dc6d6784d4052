"""夹台 -> 验样台的本机 HTTP 客户端。

两台机器分别落库、分别重开，不能共用写事务；夹台只通过这些 JSON 回包
取得核发动作的归属证明，并把已固定的原采样送交验样台采纳。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


class UpstreamTransportError(RuntimeError):
    """验样台不可达或回包无法确认（对应夹台页的「待核」）。"""


@dataclass(frozen=True)
class UpstreamReply:
    status: int
    data: dict

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


class InspectionClient:
    def __init__(self, base_url: str, *, timeout: float = 10.0):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        # 本机回环不走环境代理，避免代理把 127.0.0.1 请求截走。
        self.opener = build_opener(ProxyHandler({}))

    def _request(self, method: str, path: str, payload: dict | None = None) -> UpstreamReply:
        url = f'{self.base_url}{path}'
        data = None
        headers = {'Accept': 'application/json'}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json; charset=utf-8'
        request = Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                body = response.read().decode('utf-8')
                status = response.status
        except HTTPError as error:
            body = error.read().decode('utf-8', errors='replace')
            status = error.code
        except (URLError, OSError) as error:
            raise UpstreamTransportError(f'验样台不可达：{error}') from error
        try:
            data = json.loads(body) if body else {}
        except json.JSONDecodeError as error:
            raise UpstreamTransportError(f'验样台回包不是 JSON：{body[:120]}') from error
        if not isinstance(data, dict):
            raise UpstreamTransportError('验样台回包结构无效')
        return UpstreamReply(status, data)

    def fetch_round(self, round_id: int) -> UpstreamReply:
        return self._request('GET', f'/api/clamp/rounds/{round_id}')

    def adopt_capture(self, payload: dict) -> UpstreamReply:
        return self._request('POST', '/api/clamp/adopt', payload)
