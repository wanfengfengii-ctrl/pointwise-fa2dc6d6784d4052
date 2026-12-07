"""夹台操作页：首页、换板控制与原采样办理页。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from bindery.clamp.store import ClampCapture, ClampStore
from bindery.clamp.wiring import BOARDS
from bindery.workbench.status_page import html_text, notice, page

if TYPE_CHECKING:
    from bindery.clampbench import Rig

SWAP_GUIDE = '''
<section class="swap-guide">
<h2>何时可以换板</h2>
<ul>
<li><strong>开始双路采样之前</strong>：换板请求直接生效，台架实装板立即改变。</li>
<li><strong>开始与实取之间（采样在途）</strong>：可以请求换板，台架立即实装所选板；
本次实取的「实用板」以脉冲时触点记录的板为准，原始 A/B 按该板接线取路。</li>
<li><strong>取回并固定原采样之后</strong>：仍可换板且立即生效，但已固定的原始读数、
实用板与采用通道不再改变；补送或重投始终按原采样号与冻结出处办理。</li>
<li>台架初始装 P-B：P-A 的 A 接 L、B 接 R；P-B 的 A 接 R、B 接 L。</li>
</ul>
</section>'''


def _board_choices(current: str, *, name: str = 'board') -> str:
    radios = ''.join(
        f'<label><input type="radio" name="{name}" value="{board}"'
        f'{" checked" if board == current else ""}> {board}</label>'
        for board in BOARDS)
    return f'<div class="board-choice">{radios}</div>'


def clamp_home_page(store: ClampStore, rig: Rig, message: str | None = None) -> str:
    current = rig.current_board()
    captures = store.list_captures()
    rows = ''.join(
        f'<tr><td><a id="capture-link-{cap.id}" href="/clamp/captures/{cap.id}">{cap.id}</a></td>'
        f'<td>{cap.round_id}</td><td>{cap.action_id}</td><td>{html_text(cap.position)}</td>'
        f'<td>{html_text(cap.stage)}</td><td id="home-delivery-{cap.id}">{_delivery_label(cap.delivery)}</td>'
        f'<td>{html_text(cap.used_board or "—")}</td><td>{html_text(cap.channel or "—")}</td></tr>'
        for cap in captures)
    table = (f'<div class="table"><table><thead><tr><th>原采样号</th><th>验样轮</th>'
             f'<th>核发动作</th><th>观察位</th><th>采样阶段</th><th>送件状态</th>'
             f'<th>实用板</th><th>通道</th></tr></thead><tbody>{rows}</tbody></table></div>'
             if captures else '<p>尚无原采样记录。</p>')
    suggested = store.next_capture_id()
    body = notice(message) + f'''
<p><a href="/bench">打开试件控制台架（填 L/R 并触发实取）</a></p>
<p>当前实装板（在用板）：<strong id="home-live-board">{html_text(current)}</strong></p>
{SWAP_GUIDE}
<section><h2>开始双路采样</h2>
<p>使用验样页核发的原验样轮号与开侧动作号；capture 为本次原采样号，同号同参可复领。</p>
<form id="clamp-start" method="post" action="/clamp/start">
<label for="start-round">验样轮号 round</label><input id="start-round" name="round" inputmode="numeric" required>
<label for="start-action">核发开侧动作号 action</label><input id="start-action" name="action" inputmode="numeric" required>
<label for="start-capture">原采样号 capture</label><input id="start-capture" name="capture" inputmode="numeric" value="{suggested}" required>
<button>开始双路采样</button></form></section>
<section><h2>请求换板</h2>
<form id="mount" method="post" action="/clamp/mount">
{_board_choices(current)}<button>请求换板并实装</button></form></section>
<section><h2>原采样列表</h2>{table}</section>'''
    return page('夹台操作台', body)


def _delivery_label(delivery: str) -> str:
    return {
        'waiting': '待送',
        'checking': '待核',
        'adopted': '已采用',
        'incompatible': '待核·归位不相容',
        'conflict': '待核·归属冲突',
    }.get(delivery, delivery)


def _swap_state(cap: ClampCapture, live_board: str, events) -> str:
    if cap.stage == 'armed':
        return (f'采样在途（已开始、尚未取回固定）；当前在用板 {live_board}。'
                '此时换板立即实装，实用板以实取脉冲触点记录为准。')
    if cap.used_board != live_board:
        return (f'原采样固定后在用板已变为 {live_board}，与实用板 {cap.used_board} 不同；'
                f'原采样仍按 {cap.used_board}/{cap.channel} 采用，换板不影响原采样。')
    return f'在用板与实用板一致（{cap.used_board}）；固定后未发生影响本采样的换板。'


def capture_page(store: ClampStore, rig: Rig, inspection_url: str, cap: ClampCapture,
                 message: str | None = None, *, http_note: str | None = None) -> str:
    live_board = rig.current_board()
    events = store.mount_events(cap.id)
    event_lines = ''.join(
        f'<li>换板事件 {event.id}：实装 {html_text(event.board)}'
        + (f'（关联原采样 {event.capture_id}）' if event.capture_id is not None else '')
        + '</li>' for event in events)
    event_block = f'<ul id="mount-events">{event_lines}</ul>' if event_lines else '<p>本采样尚无关联换板事件。</p>'

    if cap.stage == 'fixed':
        raw_block = (f'<dl><dt>原始读数</dt><dd id="raw-readings">脉冲 {cap.pulse} · '
                     f'原始 A={cap.raw_a} · 原始 B={cap.raw_b}</dd>'
                     f'<dt>实用板（实取当时接入）</dt><dd id="used-board">{html_text(cap.used_board)}</dd>'
                     f'<dt>采用通道与读数</dt><dd id="adopted-channel">{html_text(cap.channel)} '
                     f'→ {html_text(cap.position)} = {cap.adopted_code}</dd></dl>')
        read_form = f'''
<form id="capture-read" method="post" action="/clamp/read">
<input type="hidden" name="capture" value="{cap.id}">
<button>重新取回并核对固定</button></form>'''
        if cap.delivery == 'adopted':
            delivery_block = (f'<p class="notice" id="capture-adopted-note">验样台已采用本原件：'
                              f'{html_text(cap.detail or "")}</p>'
                              f'<p><a href="{inspection_url.rstrip("/")}/rounds/{cap.round_id}">'
                              f'回到验样轮 {cap.round_id} 领单</a></p>')
            send_form = ''
        else:
            send_form = f'''
<form id="capture-send" method="post" action="/clamp/send">
<input type="hidden" name="round" value="{cap.round_id}">
<input type="hidden" name="action" value="{cap.action_id}">
<input type="hidden" name="capture" value="{cap.id}">
<button>向验样台送交原采样</button></form>'''
            if cap.delivery == 'incompatible':
                delivery_block = (f'<p class="notice" id="capture-incompatible">归位读数不相容（422）：'
                                  f'{html_text(cap.detail or "与相容校样不符")}。原采样已保留，'
                                  '可凭原采样号查阅；验样轮未添正式实见。</p>')
            elif cap.delivery == 'checking':
                delivery_block = (f'<p class="notice" id="capture-checking">送件尚未确认（待核）：'
                                  f'{html_text(cap.detail or "验样台未确认")}。可重投原件。</p>')
            else:
                delivery_block = '<p id="capture-waiting">原采样已固定，状态：待送。</p>'
    else:
        raw_block = (f'<dl><dt>原始读数</dt><dd id="raw-readings">尚未实取'
                     f'（双路接收器 {cap.channel_receiver} / 触点接收器 {cap.contact_receiver} 已布防）</dd>'
                     '<dt>实用板</dt><dd id="used-board">实取并取回后固定</dd></dl>')
        read_form = f'''
<form id="capture-read" method="post" action="/clamp/read">
<input type="hidden" name="capture" value="{cap.id}">
<button>取回并固定原采样</button></form>
<p>若尚未在试件台架触发实取，本操作返回 409；请先到 <a href="/bench">试件控制页</a>
填入实际 L、R 并触发一次实取。</p>'''
        send_form = ''
        delivery_block = '<p id="capture-waiting">采样在途：实取固定后才可送交（当前状态：待送）。</p>'

    mount_form = f'''
<form id="capture-mount" method="post" action="/clamp/mount">
<input type="hidden" name="capture" value="{cap.id}">
{_board_choices(live_board)}<button>请求换板并实装</button></form>'''

    body = notice(message or http_note) + f'''
<p><a href="/">返回夹台首页</a> · <a href="/bench">试件控制台架</a></p>
<h1>原采样 {cap.id}</h1>
<p>验样轮 <a href="{inspection_url.rstrip('/')}/rounds/{cap.round_id}">{cap.round_id}</a> ·
核发动作 {cap.action_id} · 观察位 <strong id="capture-position">{html_text(cap.position)}</strong></p>
<p>送件状态：<span id="capture-delivery-state">{_delivery_label(cap.delivery)}</span> ·
采样阶段：{('已固定' if cap.stage == 'fixed' else '已开始待实取')}</p>
<section>{raw_block}
<p>在用板（台架当前实装）：<strong id="live-board">{html_text(live_board)}</strong></p>
<p>换板状态：<span id="swap-state">{html_text(_swap_state(cap, live_board, events))}</span></p>
{event_block}
</section>
{SWAP_GUIDE}
<section><h2>办理动作</h2>{delivery_block}{read_form}{send_form}{mount_form}</section>'''
    return page(f'夹台原采样 {cap.id}', body)
