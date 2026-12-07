# 夹台开侧验样

装订验样台沿用 README 的样帖登记、发版和领单。夹台轮使用原验样轮号与核发的开侧动作号。两块接线板均接两路，P-A 的 A 接 L、B 接 R，P-B 的 A 接 R、B 接 L。现场只认同次实取时实际接入的板。开采前和原件已在夹台固定后，有效换板请求可直接办。在途请求可显示待换或已换，以页面说明为准。实用板和在用板可能不同。

## 浏览器入口

表单沿用 `application/x-www-form-urlencoded`。`sample`、`edition`、`round`、`action`、`capture` 均为正整数号码。夹台操作页从夹台首页可达，验样页沿用原轮号地址。

| 所在台 | 操作 | 请求及表单字段 |
| --- | --- | --- |
| 验样台 | 开夹台轮 | `POST /clamp/open`，`sample`、`edition` |
| 验样台 | 查看轮况与核发动作 | `GET /rounds/{round}` |
| 夹台 | 请求换板 | `POST /clamp/mount`，`board` |
| 夹台 | 开始双路采样 | `POST /clamp/start`，`round`、`action`、`capture` |
| 夹台 | 取回并固定原采样 | `POST /clamp/read`，`capture` |
| 夹台 | 查阅原采样 | `GET /clamp/captures/{capture}` |
| 夹台 | 向验样台送交原采样 | `POST /clamp/send`，`round`、`action`、`capture` |
| 验样台 | 领单和查单 | 原 `POST /issue`、`GET /slips/{number}` |

开夹台轮沿用原样帖与固定校样归属，以及普通开轮及复领规则。已有轮按其原轮型办理。夹台轮的校样预置侧须为 L 或 R。若首窗已足以定向，可直接领单。待开侧时，验样页展示核发的动作号及观察位。手填首窗沿用 `POST /report`。

夹台显示是否已经取得原采样。实取未完或归属待核时，夹台读取返回 409，原采样办妥后可凭原号继续。已固定的原采样可在验样台不可达时查阅，换板后仍可用同一次采样补送。送件未能确认时反馈待核，可重投原件。归位读数不相容时返回 422，仍可按原采样号查回已用的那次实取。回包状态和原采样出处可从网页查阅。字段格式有误为 400，所查样帖、校样、轮、采样或单号未知为 404，已有号码间的归属不符为 409。

## 原始台架

从仓库根目录分别启动两台。重开时给每台原来的路径，台架库单独保存物理输入。

```sh
python3 -B -m bindery.workbench.http --db workbench.sqlite3 --port 8765
python3 -B -m bindery.clampbench --db clamp.sqlite3 --rig rig.sqlite3 --port 8766 --inspection-url http://127.0.0.1:8765
```

夹台的 `/bench` 是模拟试件控制页。从该页填入实际 L、R 整数并触发一次实取。网页显示当前实装板及触发产生的脉冲号。台架初始装 P-B。`Rig` 可通过 `connect` 打开独立台架库。`current_board()` 查询当前实装板，`mount(board)` 使指定板实际生效。`arm_channels()` 与 `arm_contact()` 各返回一路接收器号。`read_channels(number)` 可取一路接收器记录的脉冲号和 A/B 值，`read_contact(number)` 可取另一路记录的脉冲号和触点值，未触发时返回 `None`。触点 0 对应 P-A，1 对应 P-B。每个接收器只接下一个实取脉冲，旧接收记录可读。触发按钮控制实取时刻，可以在开采前留在该页，等另一页开采或请求换板后再按。试件控制页没有验样号和装订单。

## 一张样帖的核对

用普通样例开夹台轮，填首窗 0，得到预置 L。试件填 L=7、R=0，在 P-B 实取可见 A=0、B=7。夹台固定原采样后，先换成 P-A，再重开两台并送交原采样。装订单应为南向，列正式 L=7、原采样号、P-B 和通道 B。在另一轮于开采和实取之间请求换板，按页面显示的实装板核对原始 A/B，正式 L 仍是 7。普通样例首窗 0 后另用普通轮报 L=0，可领北向单。

`.pointwise-runtime.json` 的 `start` 启动验样网页，`readiness_path` 指向可打开的本机页面。保留可运行的 `verify` 与 `demo`。新增功能的验收入口 `check_clamp_flow.py` 用上述原命令在临时目录分别启动两台、沿实际页面走完开夹台轮、首窗、双路采样、固定、换板、两台重开、送交与领单，并另验一轮在途换板；它已并入运行清单 `verify`（在 `check_project.py` 与 `check_clamp_fixture.py` 之后），`demo` 指向 `tests.test_clamp.ClampPageDemo.test_clamp_south_demo`。原有 `check_project.py` 和 `check_clamp_fixture.py` 分别可重跑正常业务及台架检查；`tests/test_clamp.py` 覆盖 409/422、一次实采、同号复领与三态页面。
