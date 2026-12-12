# 本机安装与验证

支持 Python 3.10+。运行和测试只用标准库与 IANA 时区数据。无需 Node、数据库服务、云账号或 GPU。进入解压后的项目根目录，确认里面有 `care_circle`、`tests` 和 `config.example.json`。以下是 PowerShell 示例，其他系统按本机解释器路径替换。

### 1　创建隔离环境

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -c "from zoneinfo import ZoneInfo; print(ZoneInfo('Asia/Shanghai'))"
```

仅在上一步找不到时区时，按需安装外部时区数据包。下载依赖需网络，仓库不捆绑该包。

```powershell
.\.venv\Scripts\python.exe -m pip install tzdata
```

### 2　仅用合成数据试用

```powershell
.\.venv\Scripts\python.exe -B -m care_circle --demo --port 8790
```

浏览器访问 [本机入口](http://127.0.0.1:8790/)。若端口占用可改用另一空闲端口。演练使用临时 SQLite，拒绝采集。场景和设备组合之间隔离，组合内的两个虚构身份可切换，仅用于演练。正常退出后临时数据随目录清理。演练不随时钟推进。

### 3　可选的本机持久化试接

关闭演练或选另一端口。将示例配置复制到仅本机受控用户可读写的目录，使用新文件，先以虚构名称试接。下列示例只创建缺少的配置，不替换已有文件。

```powershell
$state = Join-Path $env:LOCALAPPDATA 'CareCircleSandbox'
[IO.Directory]::CreateDirectory($state) | Out-Null
$config = Join-Path $state 'home.private.json'
if (-not (Test-Path -LiteralPath $config)) { Copy-Item -LiteralPath .\config.example.json -Destination $config }
.\.venv\Scripts\python.exe -B -m care_circle --config $config --db (Join-Path $state 'home.sqlite3') --port 8792
```

访问 [本机试接入口](http://127.0.0.1:8792/)。按 Ctrl+C 停止。持久化模式按真实时钟运行。用户界面的设备清单从配置读取，只有演练可以直接切换组合。每户独立目录、进程和端口，不得共用数据库。一个数据库只保存同一家庭的设备和跟进，不支持多租户。

- 调整 `home`、`timezone`、`observe_from`、`observe_until`、`quiet_minutes` 和 `coverage_grace_minutes`。使用同一自然日的观察时段。每个设备有稳定的 `id`、`label`、`zone`、`kind` 和布尔值 `primary`。一户配置 1 至 32 项。修改后重新启动。设备标识不要重新分配给另一件设备。
- 无摄像头时删除配置中 `kind` 为 `camera` 的项。只有门磁和按钮时全部设为辅助。雷达或其他来源只有在确认其上报语义与覆盖能力之后才设为主要来源。主要来源有多个时，只取共同连续段。可配置间隔 30–720 分钟、记录延迟 1–30 分钟。两项都不影响按钮求助。
- 可选环境变量 `CARE_CIRCLE_MEMBERS` 是 JSON 对象，键为 1–24 位英文字母或数字代号，值为各自独立生成的至少 20 位可打印 ASCII 随机口令。用进程环境或密码管理器注入，勿写入命令历史。设置后浏览器使用 HTTP Basic 登录，退出时需关闭独立浏览器会话以清掉缓存。移除成员并重启后旧凭据失效。所有已认证成员都能阅读本户记录并按状态接手，不提供只读或管理员分级。没有配置或设置为空对象时，本机用户共享同一身份，不适用于共用电脑。
- 可选 `CARE_CIRCLE_INGEST_TOKEN` 至少 32 位无空格可打印 ASCII 随机值。仅启用本户写入接口，没有读取权限。当前同一入口共享令牌，不能视为逐设备授权。只允许受信任的同机转发进程持有，未设置则拒绝接收。不要把口令、令牌、链接参数、设备序列号或家庭地址放入版本库。
- 只监听 IPv4 回环，未提供 TLS、远程登录、推送、定时评估或后台守护。跟进由页面操作登记。独立信号入库即持久化，普通问候按页面读取时的覆盖证据计算，未接手且依据消失时撤下。未接通可以再试或让另一位成员确认接手，原负责人在交接完成前保留。原负责人不可用且未发起转交时须线下联系处理。不要依赖软件处理紧急情况。

### 4　留存、升级与恢复

SQLite 文件及其 WAL、SHM 可能包含活动时间、来源、成员代号和操作记录，未内置静态加密。先取得参与者同意，避免任何真实图片、音频或私密字段。自动清理在正常试接启动或收到数据后发生，原始记录和已结束事项通常约 14 天，尚未处理的联系与最少跟进历史保留至明确结束。撤销时停止相关采集、撤掉权限并由家庭决定是否保留或清理本地资料与备份。

首次使用已有 0.1.0 库前先停进程并备份整个专用目录。启动时会创建跟进表，按仍存在的独立信号补录待办，旧标记已联系记作「历史结果待核实」，不猜测实际结果。原记录已被清除的求助无法补回。回退需停进程，保留升级后副本，恢复升级前的库和旧程序，另行核对新增跟进。只在合成副本验证过迁移。

### 5　验证

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

测试用临时目录、内存库与随机回环端口。它不需要手机或真实设备。权限与交接属于本机演练，外部设备、手机后台行为和提醒送达仍待另验。
