# 河埠社区电台短提示播出服务

编排人员提交主节目拍表，值班员核对并冻结经审核的提示，播出员按拍表兑现承诺，接班员从固定班报复盘听众实际听到的内容。播出动作由本地走拍产生实播记录和首执。

## 运行

需要 Python 3.11 标准库。在项目根目录运行完整正常回归和样例。

```sh
python3 -B check_project.py
python3 -B demo.py
```

样例在新临时目录内启用两个本地 HTTP 服务。第 10 拍实播后，第 12 拍申请冲突，第 15 拍获准。第 20 拍的短提示撤回后，主节目仍走完第 20 拍。样例重开值班端并按原收场号读取报告。业务断言失败时进程非零退出。

手动运行时，从项目根目录在两个终端分别启动。每个数据库同时由一个所属服务进程使用。停止后用相同参数启动可恢复原班次。

```sh
python3 -B -m playout.http --db playout.db --port 8761
python3 -B -m desk.http --db desk.db --playout http://127.0.0.1:8761 --port 8760
```

服务绑定本机回环地址。所有路径使用 `POST` 和 JSON 对象。正文格式错误返回 HTTP 400，未知路径返回 HTTP 404，业务裁决使用 HTTP 200 与 `state`。例如开档和推进首拍可以分别请求：

```sh
curl -sS http://127.0.0.1:8760/open -H 'Content-Type: application/json' -d '{"programme":"R","lineup":{"first":1,"last":20,"entries":[{"beat":1,"title":"开场"},{"beat":20,"title":"交班音乐"}]}}'
curl -sS http://127.0.0.1:8761/tick -H 'Content-Type: application/json' -d '{"programme":"R","beat":1}'
```

## 值班 API

| 路径 | JSON 字段 | 成功及业务裁决 |
| --- | --- | --- |
| `/open` | `programme`, `lineup` | `open` 固定拍表，同表复开可读取当前班次。`invalid_lineup` 拒绝非法拍表且可同号更正，`lineup_frozen` 保留原表。 |
| `/lineup` | `programme` | 返回拍表、`current` 和班次状态。开班尚未走拍时 `current` 为 `null`。 |
| `/revision` | `copy_id`, `text` | `registered` 保存独立修订，修订号从 1 递增。 |
| `/get_revision` | `copy_id`, `revision` | `found` 返回原修订。 |
| `/review` | `copy_id`, `revision`, `reviewer`, `approved` | `reviewed` 固定指定修订的审核决定。审核决定已固定时返回 `review_fixed`。 |
| `/preview` | `copy_id`, `revision` | `previewed` 返回核准修订的原文和审核出处。 |
| `/release` | `programme`, `copy_id`, `revision`, `prompt_id` | `released` 返回固定 `copy`。无批准、节目不存在或提示号已绑定到其他内容时拒绝。 |
| `/frozen` | `prompt_id` | `found` 返回原冻结件。 |
| `/admit` | `programme`, `request_id`, `prompt_id`, `beat` | `accepted` 承诺指定拍。原号同参续办或读回，异参拒绝。待查返回 `pending`，确定占用冲突返回 `window_conflict`，已过拍返回 `expired`。 |
| `/withdraw` | `programme`, `request_id` | `withdrawn` 确认未播且旧投递不能再起播。已播返回 `aired` 和原首执，权威结局未能确认返回 `pending`。 |
| `/status` | `programme`, `request_id` | 读取待查、受理、拒绝、撤回或实播。查不到值班原号返回 `not_found`。 |
| `/admit-flex` | `programme`, `request_id`, `prompt_id`, `early_beat`, `late_beat` | `accepted` 承诺一次双候选播出。原号同参续办或读回，异参或改用普通签发拒绝。待查返回 `pending`，确定占用冲突返回 `window_conflict`，已过首候选返回 `expired`，每档已有一张双拍单返回 `flex_exists`。办理字段详见 FLEX.md。 |
| `/flex-status` | `programme`, `request_id` | 读取双拍单办理、锁定拍、实播和原首执。未知双拍单返回 `not_found`。 |
| `/seal` | `programme`, `report_id` | `sealed` 固定并返回 `report`。结束条件或证据未齐时同号可重试，已固定的收场号不能换节目。 |
| `/read_report` | `report_id` | `sealed` 复领原班报，未知号为 `not_found`。 |

## 播出 API 和拍表口径

播出员用 `/tick` 提交 `programme` 和 `beat`，可附 `preference`（`early` 或 `late`，省略按 `early`）。响应 `advanced` 包含主条目 `main`、所在 `segment`、当拍 `aired` 及 `finished`。跳拍、重拍和节目结束后的推进均拒绝。值班台掉线时，播出端仍沿自己的持久拍钟与已收命令走拍。双拍单在首候选拍推进时从当时可播的两拍按偏好选定起拍；偏好不可用时选另一拍，选定后再不改拍。

拍表含整数 `first`、`last` 和非空 `entries`。条目由 `beat`、`title` 组成，同拍只能出现一次。可选 `segments` 内的 `start`、`end` 是含端点的区段，两段不能共享一拍。空拍的 `main` 为 `null`，若处于已标区段仍返回区段名。首末拍均可推进。整数拍使用 SQLite 的有符号整数范围。

一天的操作顺序是导入拍表、登记原文、审核指定修订、生成文字试听并冻结、签发指定拍、按拍兑现和查单、完成末拍并封存、按原收场号复领。拍差按同节目声道计算。绝对差 0 至 4 的两个有效起拍冲突，差 5 可并存。播出端的收单、核退和走拍在各自本地事务中执行。值班端在未确定撤回时仍保留可能占用，已收命令的核退结果可跨重开读回。节目内首执序从 1 递增，末拍固定最终序界限，班报按该序核验和编排。班报的原提示文字和审核出处独立于后来修订。

播出进程也提供供值班进程使用的本地接口 `/open`、`/lineup`、`/receive`、`/lookup`、`/withdraw-known`、`/evidence`，以及双拍单对应的 `/flex-receive`、`/flex-lookup`。收单带完整冻结件和原号绑定，查单与核退带 `programme`、`request_id`，取证按 `programme`。直接使用这些内部路径需要遵守值班端签发的承诺，业务调用应由值班 API 办理。双拍单的让位口径（永久失格或确认撤回后恢复）见 FLEX.md，由 `HB_FLEX_YIELD_POLICY` 环境变量在全台公布，默认 `permanent`。
