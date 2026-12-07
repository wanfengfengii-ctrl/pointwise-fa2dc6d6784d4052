import re
from dataclasses import dataclass
from html import escape

from bindery.inspection.store import IssuedAction


@dataclass(frozen=True)
class ReportSubmission:
    round_id: int
    action_id: int
    code: int


class ReportFormError(ValueError):
    def __init__(self, message: str, round_id: int | None = None):
        super().__init__(message)
        self.round_id = round_id


def field_value(fields: dict[str, list[str]], name: str) -> str:
    values = fields.get(name, [])
    if len(values) != 1:
        raise ValueError(f'字段 {name} 须恰好填写一次')
    return values[0]


def positive_id(value: str) -> int:
    if not re.fullmatch(r'[0-9]{1,19}', value):
        raise ValueError('号码须为正整数')
    number = int(value)
    if not 0 < number <= 2**63 - 1:
        raise ValueError('号码超出范围')
    return number


def parse_report_form(fields: dict[str, list[str]]) -> ReportSubmission:
    round_id = None
    try:
        round_id = positive_id(field_value(fields, 'round'))
        action_id = positive_id(field_value(fields, 'action'))
        raw_code = field_value(fields, 'code').strip()
        if not raw_code:
            raise ValueError('报码未登记，请填写实见')
        if not re.fullmatch(r'[+-]?[0-9]+', raw_code):
            raise ValueError('报码须为十进制整数')
        try:
            code = int(raw_code)
        except ValueError as error:
            raise ValueError('报码位数超出范围') from error
    except ValueError as error:
        raise ReportFormError(str(error), round_id) from error
    return ReportSubmission(round_id, action_id, code)


def render_report_form(action: IssuedAction) -> str:
    position = escape(action.position)
    return f'''
<form id="report" method="post" action="/report">
  <input type="hidden" name="round" value="{action.round_id}">
  <input type="hidden" name="action" value="{action.id}">
  <label for="code">{position} 的实见报码</label>
  <input id="code" name="code" autocomplete="off" required>
  <button>登记实见</button>
</form>'''
