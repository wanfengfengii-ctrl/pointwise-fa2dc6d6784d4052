from bindery.inspection.store import RoundRecord
from bindery.sheets.registry import SampleRecord
from bindery.workbench.report_form import render_report_form
from bindery.workbench.status_page import html_text, notice, page, round_details


def render_turn_page(record: RoundRecord, sample: SampleRecord, message: str | None = None) -> str:
    action = record.current_action
    if action is None:
        raise ValueError('操作页须有已核发的观察动作')
    heading = '看窗' if action.kind == 'window' else '打开一侧'
    origin = f'<p>{html_text(sample.name)} · 批次 {html_text(sample.batch)}</p>'
    instruction = f'<h2 id="turn">{heading} · {html_text(action.position)}</h2>'
    body = notice(message) + origin + round_details(record) + instruction + render_report_form(action)
    return page('办理折帖验样', body)
