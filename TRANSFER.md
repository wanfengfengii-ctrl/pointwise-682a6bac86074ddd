# 双垫试点的 HTTP 接口

控台仍使用 README 中的定稿、预排和冻结接口。试点只办理所选发行位置，沿用冻结的提示号、原码和起止拍。两台振垫使用不同的设备号和数据库。控台和两垫之间的业务操作均通过环回 HTTP。测试或嵌入式启动可在现有 `serve_console(db, primary_url, port=0)` 调用中增传 `device_urls={"pad-1": primary_url, "pad-2": secondary_url}`。映射中的设备地址用于试点，原参数仍可用于普通场。

## 开场和逐拍

`POST /shows` 的试点请求示例如下。`device_id` 是甲，`finish_device_id` 是乙，`order_id` 是试点位置的原单号。两垫须不同，所选冻结位置的原码至少两拍。确认两垫可按该位置推进后返回 `200`、场号和 `status: installed`。待装载时返回 `202` 和 `status: pending_install`，可用原场号同参重投。原场号改参或试点位置不符合要求返回 `409`，未知发行返回 `404`。

```json
{"show_id":"entrance","release_id":1,"slot_id":1,"order_id":"cue-1","device_id":"pad-1","finish_device_id":"pad-2"}
```

试点场对普通发单请求返回 `409`。两垫沿用 `POST /device/shows/{show}/ticks`，从第 1 拍各自连续推进，跳拍返回 `409`。两边按各自的冻结拍位实振末拍之前的原码，其他非试点拍记为静默。未办理交接时，甲可振末拍，乙末拍只记静默。实振拍的 `order_id` 是试点原单号。静默沿用 `order_id` 和 `vibration` 均为 `null`。胜负未明且影响本垫末拍时可返 202，待核不占拍，已提交拍原样复领。只有完整提示实际振出的振垫会返回首执。两垫仍各用 `GET /device/shows/{show}/receipts/{order}` 复领，尚无完整码首执时返回 `404`。

## 交接

`POST /shows/{show}/finish-transfer` 接收 `{"transfer_id":"finish-1"}`。可附 `device_id` 确认接手方，省略时取试点登记的乙。两边前缀都实振且两垫可达、末拍均未提交时，单独办理的交接须成功。甲先实振末拍则拒绝交接并保留甲原执。乙先提交末拍静默则拒绝交接，甲仍可完播。交接成功后乙断开控台也能实振末拍，甲迟到的末拍只记静默。

成功返回 `200` 和 `{"status":"transferred","transfer_id":"finish-1"}`。前缀尚未齐备或交接结果待核时返回 `202` 和 `status: pending`。交接按原号同参续办或复领，异参或另号冲突。已确定失格、原号异参或另号交接返回 `409`，未知场返回 `404`，无效字段返回 `400`。终局可在原数据库重开后以同一请求复领。

## 核收和场册

沿用 `POST /shows/{show}/reconcile` 和 `{"order_id":"cue-1"}`。两垫末拍结果未核明时返回 `status: pending`，收场报告 `status: incomplete` 并列出所选 `missing_slots`。核明后核收返回 `status: received` 和完播设备的原 `receipt`。`POST /shows/{show}/close` 在核收后签出唯一件号，之后原号复领。`GET /books/{book}` 的试点场册保留原 `show_id`、`release_id` 和 `book_id`。`pilot` 字段至少包括如下数据。`pads` 按设备号保存各自实际振出的拍序，`receipt` 保存完播原执。未经交接完播时 `transfer_id` 为 `null`。普通场和旧册照常。

```json
{
  "slot_id": 1,
  "completion_device_id": "pad-2",
  "transfer_id": "finish-1",
  "pads": {
    "pad-1": [{"beat":1,"vibration":"S"}],
    "pad-2": [{"beat":1,"vibration":"S"},{"beat":2,"vibration":"L"}]
  }
}
```

## 请求演练

冻结提示 `A=SL`，窗口 `[1,2]`。两垫先各提交第 1 拍，均实振 S。以下各场使用独立数据。

- 先推进甲的第 2 拍，再申请交接。甲实振 L，交接冲突。乙第 2 拍静默，场册保留甲的完整首执及乙的 S。
- 先推进乙的第 2 拍，再申请交接。乙已提交静默，交接冲突。甲仍可在第 2 拍实振 L。
- 两垫先只推进第 1 拍，办理交接并丢弃控台的成功回包。停控台，以原库重开两垫后分别提交第 2 拍。甲静默，乙实振 L。重投读回同一拍。重开控台用同号复领交接，再核收并按同件号查册。
- 两个 S 都已提交时暂断乙的连接，提交交接请求得到待核。若此时甲的末拍返回待核，跳到下一拍应当冲突。恢复连接后用原号继续办理。若甲已实振则交接冲突，否则在两个末拍均未提交时完成交接。

`python3 -B check_pads.py` 启动两份普通设备实例，核对独立拍账和各自首执。`python3 -B check_pads.py --transfer` 在实现试点后运行上述交接演练。失败返回非零。
