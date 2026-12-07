from html import escape

from bindery.inspection.store import RoundRecord
from bindery.slips.instructions import SlipSnapshot


def html_text(value: object) -> str:
    return escape(str(value))


def page(title: str, body: str) -> str:
    text = html_text(title)
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{text} · 折帖验样台</title><link rel="stylesheet" href="/workbench.css">
</head><body><header><a href="/">社区书艺工坊 · 折帖验样台</a></header>
<main><h1>{text}</h1>{body}</main></body></html>'''


def notice(message: str | None) -> str:
    return '' if not message else f'<p class="notice" role="status">{html_text(message)}</p>'


def round_details(record: RoundRecord) -> str:
    lines = ''.join(
        f'<li><a href="/observations/{o.id}">{html_text(o.position)} = {o.code}</a></li>'
        for o in record.observations
    )
    progress = f'<ol>{lines}</ol>' if lines else '<p>尚无正式实见</p>'
    return (f'<p>样帖 <a href="/samples/{record.sample_id}">{record.sample_id}</a> · '
            f'校样 <a href="/proofs/{record.edition_id}">{record.edition_id}</a> · '
            f'验样轮 <a id="current-round" href="/rounds/{record.id}">{record.id}</a></p>'
            f'{progress}')


def render_inspection_status(record: RoundRecord, message: str | None = None) -> str:
    body = notice(message) + round_details(record)
    if record.state == 'decided':
        body += f'''
<h2>装订方向：{html_text(record.direction)}</h2>
<form id="issue" method="post" action="/issue">
  <input type="hidden" name="round" value="{record.id}">
  <button>领取装订验样单</button>
</form>'''
        return page('验样已定向', body)
    if record.state == 'replace':
        body += f'<p>{html_text(record.reason)}</p>'
        return page('需另取样', body)
    body += f'<p><a href="/rounds/{record.id}">复领当前操作页</a></p>'
    return page('继续验样', body)


def render_slip_page(snapshot: SlipSnapshot, *, claimed: bool = False) -> str:
    lines = ''.join(f'<li>第 {o.sequence} 步 · {html_text(o.position)} = {o.code} '
                    f'<a href="/observations/{o.observation_id}">实见 {o.observation_id}</a></li>'
                    for o in snapshot.observations)
    clamp_block = ''
    if snapshot.capture_number is not None:
        clamp_block = f'''
<dt>夹台原采样</dt><dd id="clamp-capture">原采样号 {snapshot.capture_number}</dd>
<dt>实用板</dt><dd id="clamp-board">{html_text(snapshot.used_board)}</dd>
<dt>采用通道</dt><dd id="clamp-channel">{html_text(snapshot.adopted_channel)}</dd>
<dt>台架原始读数</dt><dd id="clamp-raw">脉冲 {snapshot.capture_pulse} · 原始 A={snapshot.raw_a} · B={snapshot.raw_b}</dd>'''
    heading = '已领取装订验样单' if claimed else '装订验样单'
    body = f'''
<p>单号 <a id="slip-link" href="/slips/{snapshot.number}">{snapshot.number}</a></p>
<h2>装订方向：{html_text(snapshot.direction)}</h2>
<dl><dt>样帖</dt><dd>{html_text(snapshot.sample_name)} · {snapshot.sample_id}</dd>
<dt>印样</dt><dd>{html_text(snapshot.imprint)}</dd>
<dt>批次</dt><dd>{html_text(snapshot.batch)}</dd>
<dt>固定校样</dt><dd><a href="/proofs/{snapshot.edition_id}">{snapshot.edition_id}</a></dd>
<dt>验样轮</dt><dd><a href="/rounds/{snapshot.round_id}">{snapshot.round_id}</a></dd>{clamp_block}</dl>
<h2>正式实见</h2><ol>{lines}</ol>'''
    return page(heading, body)
