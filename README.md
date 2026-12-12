<p align="center">
  <a href="https://alex-wmz.github.io/care-circle-home/"><img src="assets/hero.png" alt="相伴在家 Care Circle · 从客厅的同一个时间，得到不同的提醒" width="100%"></a>
</p>

<p align="center">
  <a href="https://alex-wmz.github.io/care-circle-home/"><b>打开互动体验</b></a>　·　
  <a href="https://github.com/Alex-Wmz/care-circle-home/releases/tag/v0.2.0">68 秒短片与下载</a>　·　
  <a href="docs/INSTALL.md">本机搭建</a>　·　
  <a href="docs/HARDWARE.md">设备接入矩阵</a>　·　
  <a href="LICENSING.md">许可</a>
</p>

# 相伴在家 · Care Circle

**一套给独居长辈和家人用的本地看护系统原型。** 家里已经有了摄像头，人不在家时，我想少翻几页记录，先知道客厅上一次有动静是什么时候。做着做着，我发现还有一件同样重要的事得放在首页。那就是，这段时间的记录到底有没有收齐？

## 同样的 10:20，试试看

假设现在是 14:40。点开下面任意一行，换个场景、拖一拖时间，再看看手机页面上的建议。

| 演练 | 最近活动 | 可核实到 | 家人看到什么 |
| --- | --- | --- | --- |
| [A · 记录连续](https://alex-wmz.github.io/care-circle-home/?case=quiet) | 10:20 | 14:35 | 连续 255 分钟没收到新活动，建议打电话问候 |
| [B · 中途断了](https://alex-wmz.github.io/care-circle-home/?case=gap) | 10:20 | 11:12 | 只能确认前面 52 分钟，后面的情况未知 |
| [C · 独立求助](https://alex-wmz.github.io/care-circle-home/?case=sos) | 10:20 | 11:12 | 14:36 按钮另有求助，优先联系家人 |
| [E · 恢复观察](https://alex-wmz.github.io/care-circle-home/?case=resume) | 10:20 | 14:35 | 13:00 才重新连续，计入 95 分钟 |
| [I · 跨过午夜](https://alex-wmz.github.io/care-circle-home/?case=tomorrow) | 另一天 | 查看未结事项 | 昨天的求助还在，接着处理 |

**在线页只演示虚构情境。** 默认方案的十个指定时点来自 [Python 引擎离线输出](docs/rehearsal-results.json)。其余滑动位置、设备增减和协作过程由前端本地模拟。刷新即可重来。可直接下载 [单个 HTML 文件](https://github.com/Alex-Wmz/care-circle-home/releases/download/v0.2.0/Care-Circle.html) 离线打开。它不会接入家庭设备、拨打电话或发送通知。

<p align="center"><a href="https://github.com/Alex-Wmz/care-circle-home/releases/tag/v0.2.0"><img src="assets/reel.gif" alt="客厅的设备组合、原理示意与家庭交互演练" width="720"></a></p>

## 在自己的电脑上运行

下载 [v0.2.0 源码](https://github.com/Alex-Wmz/care-circle-home/archive/refs/tags/v0.2.0.zip)，解压后进入包含 `care_circle` 的目录。使用 Python 3.10 及以上版本，确认系统具备 IANA 时区数据。

```sh
python -B -m care_circle --demo
```

打开 [本机页面](http://127.0.0.1:8790/)。试着在求助场景用家人甲接手、登记暂未接通、请求交接，再切到家人乙确认接手。退出程序后临时库随之清理。遇到缺少时区数据、端口冲突或想试接自己的设备，请先看 [安装与隔离指南](docs/INSTALL.md)。

```sh
python -B -m unittest discover -s tests -v
```

[十组演练](docs/REHEARSAL.md) 包含断线、恢复、重复上报、独立求助和跨日未结。用 `python -B -m tests.test_rehearsal` 打印结果。

## 从家里现有的设备开始

- **有摄像头**　读取设备或本地检测器产生的事件。仓库提供 Frigate、乐橙消息转换示例，不包含厂商账号、录像、取流服务或 SDK。
- **不装摄像头**　可以从人体感应和门磁开始。门磁记录开门，不能单独证明有人留在家中。毫米波雷达的持续存在状态还要按具体设备验证。
- **只要能主动求助**　按钮单独上报，记录有缺口也能创建独立待办。没有合适的主要来源就不推算静默时长。

详细对照见 [硬件矩阵](docs/HARDWARE.md) 和 [适配器与接口示例](adapters/README.md)。接入示例、数据转换测试和具体型号的实机验证是三件不同的事。

## 里面是怎么做的

![从事件、覆盖区间到家庭跟进的处理路径](assets/architecture.png)

- **两条时间线**　事件表示某时收到一条线索。覆盖区间表示哪段历史可核实。有多个主要来源时需要共同连续，恢复后重新计时。单条心跳不能填补缺口。
- **家庭跟进**　直接求助独立入队。看过、接手、暂未接通、请求转交、确认接手、已联系和结束处理分别记录。换日、重启和后来又有活动，都不应抹去未结求助。
- **近七天参考**　只取主要来源全天完整、首末活动相隔至少一小时的日子。至少三个有效日才显示首末活动时刻的中位数。这是设备记录的统计，无法据此判断起床、睡眠或健康状况。

## 适用范围

当前版本供技术体验和本机验证。网页默认只在回环地址提供服务。持久化试接若未配置本机成员，会共用一个本机身份。默认不提供公网接入、手机后台通知、远程多家庭权限、自动呼叫或救援保障。没有真实硬件兼容性承诺。请尊重长辈意愿，先约定记录范围和谁可以查看，保留日常联系与原有求助方式。

## 许可与反馈

项目按 [PolyForm Noncommercial 1.0.0](LICENSE) 公开源码。非商业使用免费，许可范围外的商业使用请[另行联系](LICENSING.md)。反馈问题时请用虚构事件和示例配置，勿在公开 Issue 中附上家庭记录、真实设备标识、地址或密钥。
