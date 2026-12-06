# 社区剧场固定触觉提示服务

编排员用舞监给出的拍窗预排节目。值班员使用冻结拍表办理固定提示，从实际振动首执确认观众收到哪一条提示。领班按冻结应交项核对收场并按件号查册。

## 运行

需要 Python 3.11 标准库。完整回归和独立演示分别运行：

```sh
python3 -B check_project.py
python3 -B -m tests.test_day DayTests.test_full_day
```

演示在新临时目录中启动两个环回 HTTP 服务并使用独立数据库。示例来自 `examples/`，以实际回包和设备持久实振断言结果。完整回归入口 `check_project.py` 由运行平台提供，测试也可用 `python3 -B -m unittest discover -v` 直接发现。

手动运行时，在两处终端分别启动下列服务。再次用同一路径启动会保留原资料、拍账和场册。

```sh
python3 -B -m device.http --db device.sqlite --port 8766 --device-id pad-1
python3 -B -m console.http --db console.sqlite --port 8765 --device-url http://127.0.0.1:8766
```

## 一场节目

1. 编排员从节目单取提示号，录入 `examples/codebook.json` 中的入场 SL、候场 SS、散场 LS。
2. 提交图例校验。S 为短振，L 为长振；定稿中的码字非空、唯一且互不为前缀。
3. 导入 `examples/program.json` 中按节目顺序排列的提示拍窗 `[1,3]`、`[2,5]`。
4. 预排入场 1–2、候场 3–4。拍窗为整数闭区间；取 1、窗口起点、前条末拍加一三者的最大值为起拍，按整码长度占用连续拍。末拍可等于窗尾。缺失、空值、布尔和非整数端点均无效。第一处失败即退回整个预排。
5. 冻结指定预排，保存其原定稿图例、原拍窗及排定拍表。另录新版图例不会改动旧发行。
6. 装载发行后发出固定原单，设备从第 1 拍推进，实振为 `S L S S`。空闲拍记作静默。完整码实际振出才生成首执。
7. 按原单核收首执。失答或重开后，设备可重投原拍，控台可核回原执。
8. 收场核对全部冻结条目。未发单及实振完成但尚未核收的条目均列欠项。齐备时封册，用件号可复领原执、实振和发行出处。

## 控台 JSON API

| 方法及路径 | 请求对象与结果 |
| --- | --- |
| `POST /codebooks` | `{"entries":[{"cue_id":"入场","code":"SL"}]}`。返回 `codebook_id` 和 `entries`。非法图例返回 422。 |
| `POST /previews` | `{"codebook_id":1,"cues":[{"cue_id":"入场","window":{"start":1,"end":3}}]}`。返回 `preview_id`、`codebook_id` 和排定 `cues`。无法排入时返回 422，含 `cue_id` 和从 1 起的 `position`，未保存预排。未知图例返回 422。 |
| `POST /releases` | `{"preview_id":1}`。返回 `release_id`、`preview_id`、`codebook_id`、`entries` 和 `cues`。未知预排返回 404。 |
| `POST /shows` | `{"show_id":"evening","release_id":1,"device_id":"pad-1"}`。返回 `installed` 或 `pending_install`，确认后带 `installation`。省略 `show_id` 时由控台分配。待装载时用原场号同参重投。异参返回 409，未知发行返回 404。 |
| `POST /shows/{show}/cues` | `{"order_id":"entrance-1","cue_id":"入场"}`。返回 `accepted` 或 `pending_dispatch`。场未装载、原号异参、位置已被占用或起拍已过返回 409。设备交接失答时用原号同参重投。 |
| `POST /shows/{show}/reconcile` | `{"order_id":"entrance-1"}`。返回 `pending` 或带 `receipt` 的 `received`。未知原单返回 404，证据不符返回 409。 |
| `POST /shows/{show}/close` | `{}`。返回 `incomplete` 和有序 `missing`、`missing_slots`，或 `sealed` 和 `book_id`。已封场次复领原号，未知场返回 404。 |
| `GET /books/{book}` | 返回冻结场册，未知件号返回 404。 |

排定条目包括 `slot_id`、`cue_id`、`code`、`window`、`start_beat`、`end_beat`、`length`。同一图例提示出现多次时，发单须同时传其 `slot_id`。场号、设备号、原单号、提示号使用非空字符串；路径中的标识以 URL 路径段编码。定稿、预排、发行、件号为正整数。响应错误对象含 `error` 和 `message`。

## 设备 JSON API

- `POST /device/shows/{show}/install` 接收 `device_id` 和控台发行响应 `release`。回交场号、设备、发行和 `installation_id`。同版重装读回原凭据并保留拍位。
- `POST /device/shows/{show}/orders` 接收 `release_id`、`order_id`、`cue_id`、`slot_id`，绑定已装载发行上的固定条目。已接纳请求可原样重投；新单须在起拍推进之前交到。
- `POST /device/shows/{show}/ticks` 接收 `{"beat":1}`。回包含 `output` 及在该拍成立的 `receipts`。静默的 `vibration` 和 `order_id` 为 `null`。正整数拍从 1 连续推进，跳拍返回 409，已提交拍返回原记录。
- `GET /device/shows/{show}/receipts/{order}` 读取原首执，尚无首执时返回 404。首执含场、发行、码表、原单、冻结位置、辨识出的提示和实际拍序。

实振由设备拍账模拟。`examples/raw_beats.json` 给出 S、L、R 的原始振型样例及可扣留的送拍请求；固定提示码表只收 S 和 L。测试传输夹具可暂扣请求、丢弃设备提交后的回包及按原数据库路径重开。设备与控台分别以各自持久记录应答重投。
