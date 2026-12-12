# 设备接入

家庭页使用事件摘要。设备或家庭网关负责识别原始信号并提交最小字段。

## 统一接口

对已配置的来源发起 `POST /api/v1/sources/{source_id}/events`。以时区明确的 ISO 8601 时间记录事件发生时刻。重复投递沿用同一个 `event_id`。同一家庭如果既通过 HA 又通过 Frigate 接到同一设备，任选一种入口，以免同一个事件被记两遍。

```json
{
  "event_id": "synthetic-1",
  "kind": "motion",
  "occurred_at": "2026-01-15T08:43:00+08:00"
}
```

事件类型为 `motion`、`presence`、`person`、`door_open`、`sos`、`possible_fall` 或 `check_in`。HTTP 鉴权头为 `Authorization: Bearer <运行实例的采集令牌>`，在运行服务的机器通过 `CARE_CIRCLE_INGEST_TOKEN` 配置。入口如 `http://127.0.0.1:8790/api/v1/sources/example-motion/events`。启用采集的实例与合成预览分别启动。

另有 `POST /api/v1/sources/{source_id}/coverage`，接收 `{"start":"ISO 时间","end":"ISO 时间"}`，用于报告经核实的连续覆盖区间。补历史事件、收到一条新活动、网关连接成功或者只看见设备当下在线，都不足以补齐过去的覆盖区间。接入时应独立检查数据是否连续，存在断连、历史页遗漏、状态过期时保留空档。

## 可用的转换器和配置样例

| 来源 | 转换范围 | 验证范围 |
| --- | --- | --- |
| Home Assistant | 人体移动、存在感应、门磁从 `off` 切到 `on`。另附隔离用的人工求助测试事件 | 配置样例，待家庭网关验证 |
| Frigate | `frigate/events` 中指定镜头可信的人体目标。开始时间与目标 ID 在更新或结束时沿用 | 合成消息测试，MQTT 订阅与转发桥由部署者接入 |
| 乐橙开放平台 | 已授权的指定设备通道。能力消息 `detection.person.detected`，或旧 IoT 人形事件 `33000` | 合成消息测试，回调接收、校验、轮询或真实授权由部署者接入 |

Home Assistant 由自动化向本服务发出事件。复制适用的 [HA 配置片段](home-assistant.example.yaml)，替换示例实体并在本服务配置对应的 `pir`、`radar`、`contact` 或 `button` 来源。该片段只上报活动及人工测试事件，`unknown`、`unavailable` 和启动时初始状态都无法直接满足示例中的 `off` 到 `on` 条件。它没有采集覆盖上报，因此单独使用该片段时，缺少活动只能按记录未收齐处理。

以 HA 的 `secrets.yaml` 保存下列两个值，令牌换成自己的。当前运行方式仅监听回环地址，HA **进程**需能访问同一网络命名空间的回环接口。两者分处不同容器或机器时需要另行配置受控通道。求助测试可在 HA 开发者工具中手动触发 `care_circle_test_sos`。

```yaml
care_circle_events_url: "http://127.0.0.1:8790/api/v1/sources/{{ source_id }}/events"
care_circle_authorization: "Bearer REPLACE_WITH_YOUR_INGEST_TOKEN"
```

Frigate 和乐橙转换器可用 Python 导入，也可以用 `python -m adapters frigate --camera example-hall` 或 `python -m adapters imou --device-id example-device --channel-id 0`，从标准输入读取一条 JSON，有匹配结果时输出标准事件 JSON。部署时将已授权的设备通道映射到自己的 `source_id`，确认输入可信后再送入接口。转换器只输出事件 ID、类型和时间。Frigate 使用目标开始时间，乐橙能力事件使用平台报文的上报时间，旧 IoT 事件使用 UTC 报警时间。乐橙能力事件历史可逐条转换 `messages[]`，平台迟报时保留这一时间口径。

后续可把 Zigbee、Matter 或其他支持的传感器先接入家庭网关，再复用同一事件接口。摄像头能否通过 Frigate 产生人形事件取决于摄像头取流能力、型号和本地检测配置。单纯画面变化、门打开或传感器存在信号，分别表达各自的物理现象。即使有人形记录，也只能说明设备检出了一个人体目标。仅具备移动或人形能力的设备不能提供跌倒信号。

- [Home Assistant RESTful Command](https://www.home-assistant.io/integrations/rest_command/)
- [Home Assistant 实体状态说明](https://www.home-assistant.io/docs/configuration/state_object/)
- [Frigate MQTT 消息字段](https://docs.frigate.video/integrations/mqtt/)
- [乐橙能力事件中的人形检测](https://open.imou.com/document/capabilities/detection/person/detected/)
- [乐橙告警历史的字段和时间](https://open.imou.com/document/api/alarms/history/)
- [乐橙旧版 IoT 事件格式](https://open.imou.com/document/pages/babad5/)
- [Zigbee2MQTT 设备可用性说明](https://www.zigbee2mqtt.io/information/availability.html)
- [ONVIF 设备 Profile 说明](https://www.onvif.org/profiles/)

## 0.2.0 接入检查

1. 先在独立试接配置里给每个来源固定 ID。HA 示例中的 example-motion、example-door、example-presence、example-sos-test 要分别对应 pir、contact、radar、button。它们不等于默认配置的 ID，请改成一致，删掉未使用的触发器。
2. 各设备只提交自己的能力。pir 接受 motion，camera 接受 person 或 motion，contact 只接受 door_open，radar 接受 presence、motion、possible_fall，button 接受 check_in 或 sos。generic 允许全部类型，仅限已验证的受信来源。不要用普通移动冒充求助或疑似跌倒。
3. 不要用 GET 获取数据。写入只走 POST，Content-Type 为 application/json，最大 4096 字节。事件 ID 用字母数字开头，后续允许字母数字和下划线、点、冒号及连字符，总长最多 96 字符。每个来源单独去重。同一 ID 必须保持相同种类和时间，时间精度为整秒。请求内容只含前文示例字段，时间不能晚于接收时刻或早于约 14 天。覆盖的结束须晚于起点，单段最长 25 小时。
4. 新写入返回 201，重复重试返回 200，冲突、类型或时间不符返回 400，采集令牌错误返回 401，非本机 Host 返回 403，来源未知或入口未开启返回 404。确认响应并记录遗漏。网络中断、无法证明历史连续或检测进程停机都要保留缺口。
5. 转换器只解析报文，无消息订阅、联网拉取或签名验证。现场需由上游核验来源、授权范围、设备和通道，隔离写令牌。数据库不能证明外部提交的 coverage 真实。当前没有自带通知网关、手机送达或自动求救。
