"""验样页上的夹台轮面板：核发动作、送件三态与采纳出处。"""

from __future__ import annotations

from bindery.inspection.clamp_adoption import ClampLinkStore
from bindery.inspection.store import RoundRecord
from bindery.workbench.status_page import html_text, notice, page, round_details

CLAMP_BENCH_URL = 'http://127.0.0.1:8766/'

STATE_WAITING = '待送'
STATE_CHECKING = '待核'
STATE_ADOPTED = '已采用'


def clamp_delivery_state(links: ClampLinkStore, record: RoundRecord) -> tuple[str, str | None]:
    adoption = links.get_adoption_for_round(record.id)
    if adoption is not None:
        return STATE_ADOPTED, None
    deliveries = links.list_deliveries(record.id)
    if deliveries:
        latest = deliveries[-1]
        if latest.outcome == 'incompatible':
            return STATE_CHECKING, latest.detail or '归位读数不相容'
        if latest.outcome == 'conflict':
            return STATE_CHECKING, latest.detail or '归属核对未通过'
        return STATE_CHECKING, latest.detail or '原件已送交，等待验样台确认'
    return STATE_WAITING, None


def _provenance_block(adoption) -> str:
    from bindery.clamp.wiring import SIDE_BY_CHANNEL
    position = SIDE_BY_CHANNEL[adoption.board][adoption.channel]
    return f'''
<dl class="clamp-provenance">
<dt>原采样号</dt><dd id="round-clamp-capture">{adoption.capture_id}</dd>
<dt>实用板</dt><dd id="round-clamp-board">{html_text(adoption.board)}</dd>
<dt>采用通道</dt><dd id="round-clamp-channel">{html_text(adoption.channel)}（实取当时接到 {html_text(position)}）</dd>
<dt>台架原始读数</dt><dd>脉冲 {adoption.pulse} · 原始 A={adoption.raw_a} · B={adoption.raw_b}</dd>
<dt>正式实见</dt><dd><a href="/observations/{adoption.observation_id}">实见 {adoption.observation_id}</a>
（{html_text(position)} = {adoption.code}）</dd>
</dl>'''


def render_clamp_round_page(connection, record: RoundRecord, message: str | None = None) -> str:
    links = ClampLinkStore(connection)
    state_label, state_detail = clamp_delivery_state(links, record)
    adoption = links.get_adoption_for_round(record.id)

    action_block = ''
    if record.state == 'side' and record.current_action is not None:
        action = record.current_action
        action_block = f'''
<section class="clamp-action">
<h2>核发开侧动作</h2>
<p>动作号 <strong id="clamp-action-id">{action.id}</strong> · 观察位
<strong id="clamp-side-position">{html_text(action.position)}</strong>
（夹台轮的开侧不在本页手填，须由夹台按此动作双路采样、固定原采样后送交）</p>
<p><a href="{CLAMP_BENCH_URL}">打开夹台操作页（本机 8766）</a></p>
</section>'''

    first_window_decided = (
        record.state == 'decided' and adoption is None
        and len(record.observations) == 1 and record.observations[0].step == 1)

    if first_window_decided:
        first = record.observations[0]
        status_block = f'''
<section class="clamp-status" id="clamp-status-panel">
<h2>夹台轮状态：<span id="clamp-delivery-state">首窗已定向</span></h2>
<p>首窗 {html_text(first.position)} 报码 {first.code} 已使装订方向唯一，
按规程无需再开夹台侧，可直接领取固定单（单上不附夹台出处）。</p>
</section>'''
    elif state_label == STATE_ADOPTED and adoption is not None:
        status_block = f'''
<section class="clamp-status" id="clamp-status-panel">
<h2>夹台原件状态：<span id="clamp-delivery-state">{STATE_ADOPTED}</span></h2>
<p>正式开侧只取实取当时接到核发观察位的一路；换板后的在用板不改变本次采用。</p>
{_provenance_block(adoption)}
</section>'''
    elif state_label == STATE_CHECKING:
        status_block = f'''
<section class="clamp-status" id="clamp-status-panel">
<h2>夹台原件状态：<span id="clamp-delivery-state">{STATE_CHECKING}</span></h2>
<p>{html_text(state_detail or '送件尚未确认，可凭原采样号重投原件。')}</p>
<p>夹台固定的原采样仍按原号保留；归属或相容核对通过前不添正式实见。</p>
</section>'''
    else:
        status_block = f'''
<section class="clamp-status" id="clamp-status-panel">
<h2>夹台原件状态：<span id="clamp-delivery-state">{STATE_WAITING}</span></h2>
<p>待夹台按核发动作开始双路采样、取回并固定原采样，再向本台送交。</p>
<p>流程：夹台开始采样 →（开始与实取之间可请求换板）→ 试件台架触发实取 →
夹台取回固定（显示原始读数、实用板、在用板与换板状态）→ 送交本台。</p>
</section>'''

    tail = ''
    if record.state == 'decided':
        tail = f'''
<h2>装订方向：{html_text(record.direction)}</h2>
<form id="issue" method="post" action="/issue">
  <input type="hidden" name="round" value="{record.id}">
  <button>领取装订验样单</button>
</form>'''
    elif record.state == 'replace':
        tail = f'<p class="notice">{html_text(record.reason or "需另取样")}</p>'
    else:
        tail = '<p><a href="/rounds/%d">复领当前轮况</a></p>' % record.id

    body = notice(message) + round_details(record) + action_block + status_block + tail
    return page('夹台验样轮', body)
