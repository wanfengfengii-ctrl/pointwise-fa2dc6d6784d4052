from bindery.inspection.observations import accept_observation, get_observation
from bindery.inspection.sessions import get_round, open_round
from bindery.inspection.store import InspectionStore, RoundRecord
from bindery.proofs.editions import ProofEdition, ProofEditions
from bindery.sheets.registry import SampleRecord, SampleRegistry
from bindery.slips.history import SlipHistory
from bindery.slips.issuing import issue
from bindery.slips.lookup import lookup
from bindery.workbench.report_form import ReportFormError, parse_report_form
from bindery.workbench.status_page import html_text, page, render_inspection_status, render_slip_page
from bindery.workbench.turn_page import render_turn_page


class Desk:
    def __init__(self, connection):
        self.registry = SampleRegistry(connection)
        self.editions = ProofEditions(self.registry)
        self.inspections = InspectionStore(connection)
        self.history = SlipHistory(connection)

    def initialize(self):
        self.registry.initialize()
        self.editions.initialize()
        self.inspections.initialize()
        self.history.initialize()

    def present(self, record: RoundRecord, message: str | None = None) -> str:
        if record.current_action is None:
            return render_inspection_status(record, message)
        sample = self.registry.get(record.sample_id)
        return render_turn_page(record, sample, message)


def open(desk: Desk, sample_id: int, edition_id: int) -> str:
    return desk.present(open_round(desk.inspections, desk.editions, sample_id, edition_id))


def report(desk: Desk, fields: dict[str, list[str]]) -> tuple[int, str]:
    try:
        form = parse_report_form(fields)
    except ReportFormError as error:
        if error.round_id is None:
            return 400, page('报码提交有误', f'<p>{html_text(error)}</p>')
        record = get_round(desk.inspections, error.round_id)
        return 400, desk.present(record, str(error))
    result = accept_observation(desk.inspections, desk.editions, form.round_id,
                                form.action_id, form.code)
    if result.status == 'stale':
        return 409, render_inspection_status(result.round, '这张操作页已失效')
    if result.status == 'invalid':
        return 422, desk.present(result.round, '该报码与当前观察位的相容校样不符')
    observation = result.observation
    return 200, desk.present(result.round, f'已登记第 {observation.step} 条实见')


def issue_page(desk: Desk, round_id: int) -> str:
    snapshot = issue(desk.inspections, desk.registry, desk.history, round_id)
    return render_slip_page(snapshot, claimed=True)


def lookup_page(desk: Desk, number: int) -> str:
    return render_slip_page(lookup(desk.history, number))


def round_page(desk: Desk, round_id: int) -> str:
    return desk.present(get_round(desk.inspections, round_id))


def observation_page(desk: Desk, observation_id: int) -> str:
    observation = get_observation(desk.inspections, observation_id)
    return page('正式实见', f'<p>实见 {observation.id} · 动作 {observation.action_id} · '
                            f'第 {observation.step} 步</p>'
                            f'<p>{html_text(observation.position)} = {observation.code}</p>')


def sample_page(sample: SampleRecord) -> str:
    specification = sample.specification
    folds = '、'.join(f'{line.axis}={line.at}' for line in specification.folds)
    return page('样帖登记', f'<p>样帖 <a id="sample-link" href="/samples/{sample.id}">{sample.id}</a>'
                            f' · {html_text(sample.name)}</p>'
                            f'<p>印样 {html_text(sample.imprint)} · 批次 {html_text(sample.batch)}</p>'
                            f'<p>{specification.width} × {specification.height} 毫米 · 折位 {folds}</p>')


def _open_form(sample: int | str = '', edition: int | str = '') -> str:
    return f'''
<form id="open" method="post" action="/open">
<label for="open-sample">样帖号</label><input id="open-sample" name="sample" value="{sample}" required>
<label for="open-edition">校样号</label><input id="open-edition" name="edition" value="{edition}" required>
<button>打开验样</button></form>'''


def proof_page(edition: ProofEdition) -> str:
    headings = ''.join(f'<th scope="col">{html_text(p.name)}</th>' for p in edition.positions)
    rows = []
    for condition in edition.conditions:
        readings = []
        for position in edition.positions:
            code = condition.expected[position.name]
            readings.append(f'<td>{code if code is not None else "未登记"}</td>')
        rows.append(f'<tr><th scope="row">{html_text(condition.key)}</th>'
                    f'<td>{html_text(condition.direction)}</td>{"".join(readings)}</tr>')
    body = f'''
<p>校样 <a id="proof-link" href="/proofs/{edition.id}">{edition.id}</a> ·
样帖 <a href="/samples/{edition.sample_id}">{edition.sample_id}</a></p>
<p>预置首窗 {html_text(edition.first)} · 预置侧 {html_text(edition.side)}</p>
<div class="table"><table><thead><tr><th scope="col">情形</th><th scope="col">方向</th>{headings}
</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
{_open_form(edition.sample_id, edition.id)}'''
    return page('固定校样', body)


def demo_page(sample: SampleRecord, edition: ProofEdition) -> str:
    return page('普通样例', f'<p>{html_text(sample.name)} · 批次 {html_text(sample.batch)}</p>'
                            f'<p><a href="/proofs/{edition.id}">核对样例校样</a></p>'
                            + _open_form(sample.id, edition.id))


def home_page() -> str:
    return page('办理台', f'''
<p><a href="/demo">打开普通样例</a></p>
<section><h2>夹持验样</h2>{_open_form()}</section>
<section><h2>装订交班</h2>
<form id="lookup" method="get" action="/lookup">
<label for="number">装订验样单号</label><input id="number" name="number" required>
<button>查单</button></form></section>
<section><h2>排版准备</h2>
<form id="register" method="post" action="/register">
<label for="sheet">印样登记 JSON</label><textarea id="sheet" name="sheet" required></textarea>
<button>登记样帖</button></form>
<form id="publish" method="post" action="/publish">
<label for="publish-sample">样帖号</label><input id="publish-sample" name="sample" required>
<label for="proof">校样配置 JSON</label><textarea id="proof" name="proof" required></textarea>
<button>发布校样</button></form></section>''')
