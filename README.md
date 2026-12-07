# 社区书艺工坊折帖验样台

排版员导入试印登记和折向配置。验样台计算并冻结各折向的可见报码，值班员按页面处理手中的夹持样帖。装订员收到带有实际观察出处的固定单，可以在换班或改版后按原号复查。

## 启动与核验

需要 Python 3.11，使用标准库和 SQLite。启动后打开浏览器的本机 8765 端口。数据库文件由 `--db` 指定，建议放在本次工作使用的临时目录。使用同一个路径重启可继续办理。

```sh
python3 -B -m bindery.workbench.http --db "${TMPDIR:-/tmp}/bindery-workbench.sqlite3" --port 8765
```

浏览器首页可登记样帖、发布校样、开验和查单，也可从「打开普通样例」取已安装的样帖和首版。完整回归使用平台物化时提供的标准运行入口。独立演示会在测试临时目录开一份新库，经本机 HTTP 执行当天的印样录入、发版、验样、领单和查单。

```sh
python3 -B check_project.py
python3 -B -m unittest discover -s tests -t .
python3 -B -m unittest tests.test_day.DayTests.test_shift
```

夹台开侧的完整双机验收（按 CLAMP.md 原命令分别拉起验样台与夹台、
沿实际页面办理并重启两台，检查夹台送交到正式领单）可运行：

```sh
python3 -B check_clamp_fixture.py
python3 -B check_clamp_flow.py
python3 -B -m unittest tests.test_clamp
```

运行清单的 `verify` 依次执行 `check_project.py`、`check_clamp_fixture.py`
与 `check_clamp_flow.py`；`demo` 为夹台南向样帖的页面办理演示。

## 输入与校样

`data/ordinary.json` 中 `sheet` 可贴入登记框，`proof` 可贴入发版框。登记返回正整数样帖号并保留印样号、样帖名与批次。`width`、`height` 和 `folds[].at` 使用整数毫米。坐标从展开纸张正面左上角起算，轴 `x` 的折线为竖线，轴 `y` 的折线为横线。各轴的折位必须严格位于纸幅内部。

发版配置包括 `marks`、`conditions`、`positions`、`first` 与 `side`。每条标记以 `[x, y, face, code]` 提供，`face` 为 `front` 或 `back`。同一位置同一面的标记须一致。标记缺席或 `null` 均表示未登记。每条情形含唯一的 `id`、`direction` 和有序 `steps`。每一折引用已登记的轴与折位，`move` 指定活动半面 `low` 或 `high`，`stack` 指定反射后叠到固定半面的 `over` 或 `under`。校样中的折位使用折到该步时的当前坐标。折线两边都须有面片。

观察位配置含唯一的 `name`、`kind`、`view` 和整数 `point` 坐标对。`closed_top` 与 `closed_bottom` 读取闭合后的外表面。`open_fixed` 与 `open_flap` 分别读取最后一道折打开时相接的固定半面和活动半面，取读点使用两面闭合对齐时的坐标。最外层缺标时为未登记。外层边界上的点或视图之外的点不能用于校样。`first` 引用一个 `window`，`side` 引用一个 `side`。发布另发新号，各情形的版面计算结果与折序随版冻结。

## 办理一张样帖

使用样帖号和校样号开验。两号必须相属；已有在办轮时按它的固定校样继续。同一张样帖和同一校样号复领已有验样轮。没有在办轮时，可使用另一个相属校样开新轮。样例按稳定键装入，重启复用原登记与初版，已经发布的校样、在办动作和历史单据照常保留。

照页上的「看窗」或「打开一侧」办理并填实际报码。正式实见依序筛除不相容情形。空框、错误报码可从当前表单更正，`0` 可以提交。初次观察已能定向时可直接领单。普通预置流程只允许先看一窗，再开预置的一侧。首窗或开侧缺少判读依据时提示换样。开侧后仍有歧义也提示换样，并保留正式实见。失效页的提交不改记录，可用反馈页上的链接复领取当前页。

普通样例为 80×60 毫米。首个竖折的右片 x=66 反射到 x=14 并翻面。W 见 0 时还需打开 L，L 见 7 完成南向，L 见 0 完成北向。W 见 4 时两种相容折向均为北，可直接领单。校样页可核对各情形的可见报码和未登记的位置。

## 公开入口

| 操作 | 浏览器请求 | Python 业务入口 |
| --- | --- | --- |
| 登记 | `POST /register`，表单 `sheet` 为 JSON | `bindery.sheets.importing.register(registry, payload)` |
| 发版 | `POST /publish`，表单 `sample`、`proof` | `ProofEditions.publish(sample_id, configuration)` |
| 读取登记或校样 | `GET /samples/{id}`、`GET /proofs/{id}` | `SampleRegistry.get(id)`、`ProofEditions.get(id)` |
| 开验及复领 | `POST /open`，表单 `sample`、`edition`；`GET /rounds/{id}` | `bindery.inspection.sessions.open_round(store, editions, sample_id, edition_id)`、`get_round(store, round_id)` |
| 登记及核对实见 | `POST /report`，表单 `round`、`action`、`code`；`GET /observations/{id}` | `accept_observation(store, editions, round_id, action_id, code)`、`get_observation(store, observation_id)` |
| 领取固定单 | `POST /issue`，表单 `round` | `bindery.slips.issuing.issue(store, registry, history, round_id)` |
| 只读查单 | `GET /lookup?number=…` 或 `GET /slips/{id}` | `bindery.slips.lookup.lookup(history, number)` |

输入格式错误为 400，未知号码为 404，校样归属冲突、失效动作、未定向领单为 409，未能相容的正式报码为 422。手机号、账户和远程服务均不参与业务。直接调用 Python 接口时可用 `bindery.workbench.http.connect` 创建连接，并分别调用各存储的 `initialize`，连接由调用者关闭。领单按验样号生成或返回同一张固定单，每次成功领取按序记账。按单号查询保留签发时的样帖、批次、版号、方向、观察位和报码，查询不计为领取。
