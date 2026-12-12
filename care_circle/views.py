"""Server-rendered household dashboard. All dynamic text is escaped."""
from datetime import date
from html import escape
from urllib.parse import urlencode

from .workflow import ACTIONS

SCENARIOS = {"quiet": "问候", "gap": "缺口", "help": "求助",
             "resume": "恢复", "normal": "日常", "sos": "活动后求助"}
STATES = {"pending": "等家人接手", "claimed": "正在联系", "missed": "暂未接通",
          "offered": "等待他人接手", "contacted": "已联系，待确认结果", "done": "已处理",
          "legacy": "历史结果待核实"}
TYPES = {"pir": "人体感应", "camera": "摄像头", "contact": "门磁", "button": "求助按钮",
         "radar": "存在雷达", "generic": "其他设备"}
LIMITS = {
    "pir": "感应移动。静坐或走出感应范围时，可能没有新记录。",
    "camera": "只接收事件摘要。无法凭人形事件确认是谁。",
    "contact": "记录门打开的时间，无法确认谁进出，不重置主要区域计时。",
    "button": "只记录主动上报。求助与活动间隔独立处理。",
    "radar": "持续有人可能只报一次。只有明确的疑似跌倒信号才单独提示。",
    "generic": "以设备实际提供的信号为准。",
}
PLANS = {"无摄像头": "pir,contact,button", "已有摄像头": "camera",
         "混合方案": "pir,camera,contact,button", "全部示例": "pir,camera,contact,button,radar"}
PINS = {"camera": (117, 5, 135, 56), "contact": (12, 44, 110, 88),
        "pir": (269, 18, 275, 77), "button": (269, 207, 261, 131),
        "radar": (23, 207, 242, 193), "generic": (145, 233, 187, 160)}


def safe(value):
    return escape(str(value), quote=True)


def params(vm):
    if not vm["demo"]:
        return {}
    return dict(scenario=vm["scenario"], actor=vm["actor"], plan=vm.get("plan", PLANS["无摄像头"]))


def url(vm, **kwargs):
    return "/?" + safe(urlencode(params(vm) | kwargs))


def hidden(values):
    return "".join(f'<input type="hidden" name="{key}" value="{safe(value)}">'
                   for key, value in values.items())


def sheet(key, title, body):
    return f"""<section class="sheet" id="{key}" aria-label="{safe(title)}" tabindex="-1">
        <a class="back" aria-label="返回首页" href="#top"></a>
        <div class="paper"><header><h2>{safe(title)}</h2><a href="#top">完成</a></header>
        {body}</div></section>"""


def room(vm):
    elements = []
    for kind, (x, y, u, v) in PINS.items():
        matching = [i for i, s in enumerate(vm["sources"]) if s["type"] == kind]
        if not matching:
            continue
        label = TYPES[kind] + (f" ×{len(matching)}" if len(matching) > 1 else "")
        w = max(68, 14 * len(label) + 29)
        x = min(x, 382-w)
        elements.append(f"""<a href="#device-{kind}" aria-label="查看{label}">
          <path d="M{x+w/2} {y+17} L{u} {v}" stroke="white" stroke-width="3"/>
          <path d="M{x+w/2} {y+17} L{u} {v}" stroke="#a56a33"/>
          <circle cx="{u}" cy="{v}" r="11" fill="#ffc771" fill-opacity=".4" stroke="white"/>
          <circle cx="{u}" cy="{v}" r="5" fill="#f39b35" stroke="white" stroke-width="2"/>
          <rect x="{x}" y="{y}" width="{w}" height="34" rx="17" fill="#fffcf2" stroke="#d9c6a7"/>
          <circle cx="{x+13}" cy="{y+17}" r="3" fill="#c8762c"/>
          <text x="{x+22}" y="{y+22}" font-size="13" font-weight="600" fill="#24463f">{label}</text></a>""")
    return f"""<svg class="room" viewBox="0 0 390 272" aria-label="空间示意，点设备看记录">
      <image href="/room.webp" x="35.7" y="0" width="324" height="272"/>
      {''.join(elements)}</svg>"""


def axis(vm):
    # Use actual elapsed seconds, including short/long local days.
    main = [s for s in vm["sources"] if s["primary"]]
    if not main or not vm["elapsed"]:
        return "<p>暂无可对照的主要区域时段</p>"
    today = vm["day"] == vm["today"]
    end = vm["elapsed"]
    start = vm["start_offset"] if today and end >= vm["start_offset"]+3600 else 0
    start = max(start, 0)
    spans = [(start, end)]
    for s in main:
        spans = [(max(a,c), min(b,d)) for a,b in spans for c,d in s["spans"]
                 if min(b,d)>max(a,c)]
    def x(t):
        return 6 + (t-start)*318/(end-start)
    bars = "".join(f'<rect x="{x(a):.2f}" y="20" width="{x(b)-x(a):.2f}" height="5" rx="2" fill="#507e71"/>'
                   for a,b in spans)
    marks = "".join(f'<path d="M{p} 11v22" stroke="#bd722a" stroke-width="3" stroke-linecap="round"/>'
                    for p in sorted({round(x(t)) for t in vm["activity_offsets"] if start<=t<=end}))
    left = vm["range"][:5] if start == vm["start_offset"] else "00:00"
    right = vm["as_of"] if today else "24:00"
    return f"""<a href="#records" aria-label="展开时间轴"><svg viewBox="0 0 330 60" class="axis">
        <defs><pattern id="stripe" width="5" height="5" patternUnits="userSpaceOnUse">
        <path d="M0 5L5 0" stroke="#7f9da4" stroke-width="2"/></pattern></defs>
        <rect x="6" y="20" width="318" height="5" fill="url(#stripe)"/>{bars}{marks}
        <g font-size="12" fill="#65746d"><text x="5" y="52">{left}</text>
        <text x="165" y="52" text-anchor="middle">绿色为连续记录</text>
        <text x="325" y="52" text-anchor="end">{right}</text></g></svg></a>"""


def task(vm, item):
    fields = hidden(params(vm) | dict(day=vm["day"], id=item["id"], revision=item["revision"], csrf=vm["csrf"]))
    buttons = "".join(f'<button name="action" value="{a}">{ACTIONS[a]}</button>' for a in item["actions"])
    history = "".join(f'<li>{h["time"]}　{safe(h["actor"])} · {ACTIONS[h["action"]]}</li>'
                      for h in item["history"])
    log = f'<details><summary>查看联系经过</summary><ul>{history}</ul></details>' if history else ""
    return f"""<article class="task" id="task-{item['id']}">
        <small>{item['day']} · {item['time']}　{safe(item['title'])}</small>
        <h3>{safe(item['owner'])} {STATES[item['state']]}</h3>
        <form method="post" action="/review">{fields}{buttons}</form>{log}</article>"""


def source_info(vm, s):
    state = "主动上报" if s["type"] == "button" else ("覆盖连续" if s["complete"] else "记录未收齐")
    events = "".join(f'<li><time>{e["time"]}</time>{e["label"]}</li>'
                     for e in vm["events"] if e["source_id"]==s["id"])
    return f"""<h3>{safe(s['label'])} · {safe(s['zone'])}</h3>
        <p>{'主要来源' if s['primary'] else '辅助来源'} · {state} · {s['count']} 条</p>
        <ul>{events}</ul>"""


def panels(vm):
    out = []
    groups = []
    for kind, name in TYPES.items():
        sources = [s for s in vm["sources"] if s["type"]==kind]
        if sources:
            groups.append(f'<a href="#device-{kind}">{name} · {len(sources)} 件　›</a>')
            out.append(sheet("device-"+kind, name, f'<p>{LIMITS[kind]}</p>' +
                             "".join(source_info(vm,s) for s in sources) +
                             '<small>明细取当天最近 60 条事件。摆位为示意。</small><a href="#devices">全部设备 ›</a>'))
    body = '<div class="row">' + "".join(groups) + '</div><p>房间为示意图，标记仅表示设备类别。</p>'
    if vm["demo"]:
        plan = params(vm)["plan"].split(",")
        presets = "".join(f'<a href="{url(vm, plan=v, scenario="quiet")}">{k}</a>' for k,v in PLANS.items())
        checks = "".join(f'<label><input name="device" type="checkbox" value="{k}" {"checked" if k in plan else ""}> {v}</label>'
                         for k,v in TYPES.items() if k!="generic")
        body += f"""<h3>选择演练组合</h3><div class="row">{presets}</div>
        <form method="get" action="/">{hidden(dict(actor=vm["actor"], scenario="quiet", custom=1))}
        <fieldset><legend>自定义设备，至少选一件</legend>{checks}</fieldset>
        <button>应用组合</button></form><p>各组合和场景独立保存。优先用人体感应，其次摄像头。求助演练需独立按钮。</p>"""
    else:
        body += "<p>在本机配置文件中维护设备，修改后需重启本机程序。</p>"
    out.append(sheet("devices","观察来源",body))
    groups = {}
    for e in vm["events"]:
        groups.setdefault(e["time"][:2], []).append(f'<li><time>{e["time"]}</time>{safe(e["source"])} · {e["label"]}</li>')
    rows = "".join(f'<details open><summary>{hour} 时 · {len(items)} 条</summary><ul>{"".join(items)}</ul></details>'
                   for hour, items in groups.items())
    out.append(sheet("records",vm["day"]+" 时间轴",'<p>仅展示已收到的最近 60 条设备事件，可能记录了同一次活动。金色竖线标注主要活动，斜线表示未覆盖时段。</p>' +
                     (rows or "<p>所选日期暂无事件。</p>")))
    ranges = "".join(f'<li>{safe(s["label"])}　' +
                     ("、".join(a+"–"+b for a,b in s["ranges"]) or "暂无覆盖")+"</li>"
                     for s in vm["sources"] if s["primary"])
    minutes = vm["quiet_minutes"]
    text = f'从 {vm["baseline"]} 计算，已有 {minutes} 分钟连续观察。' if minutes is not None else "当前不计算活动间隔。"
    out.append(sheet("basis","记录依据",f"""<p>{vm['day']} · {safe(vm['home'])}</p><ul>{ranges}</ul>
        <p>{text} 观察时段 {vm["range"]}，达到 {vm["minutes"]} 分钟才建议问候。允许记录落后 {vm["grace"]} 分钟。</p>
        <p>记录有空档时，先检查设备电源、网关与采集程序。恢复后从连续记录重新算起。</p>
        <a href="#devices">查看设备 ›</a>"""))
    return "".join(out)


def render(vm):
    today = vm["day"] == vm["today"]
    first = vm["notice"]
    status = vm["status"]
    area = "、".join(vm["main_zones"]) or "家里"
    coverage = ("仅记录事件" if not vm["main_zones"] else "记录连续" if vm["continuous"] else "记录未收齐")
    if first and first["independent"]:
        title, info = first["title"], f'{first["day"]} {first["time"]} · {first["detail"]}'
        if first["state"] == "contacted":
            title, info = "家人已联系", f'{first["day"]} {first["time"]} 的信号仍需确认处理结果。'
    elif not today:
        title, info = "回看这一天", "已收齐全天记录。" if vm["continuous"] else "仅展示已收到的记录。"
    elif status == "quiet":
        mins = vm["quiet_minutes"]
        title = "给家里打个电话吧" if first else "这次问候已处理"
        info = f"{area}有 {mins//60} 小时 {mins%60} 分钟没记录到新活动了。"
    elif status == "gap":
        if vm["recovering"]:
            title, info = "记录正在恢复", f'从 {vm["baseline"]} 重新观察，之前的缺口仍然保留。'
        else:
            title, info = "记录未收齐", f"{area}的记录有空档，暂时无法判断活动间隔。"
    elif status == "outside":
        title, info = "现在是观察时段外", f'日常观察时段为 {vm["range"]}。'
    elif status == "events":
        title, info = "看看家里的记录", "当前没有主要来源，仅展示收到的事件。"
    else:
        title = "家里有了新动静" if vm["latest"] else "还在观察中"
        info = f'{area}最近一次活动在 {vm["latest"]}。' if vm["latest"] else "今天暂时没有新的活动记录。"
    mode = "sos" if first and first["independent"] else status
    plan = params(vm).get("plan","")
    preset = next((n for n,p in PLANS.items() if set(p.split(","))==set(plan.split(","))),"自定义")
    day = date.fromisoformat(vm["day"])
    previous = f'<a href="{url(vm,day=vm["prev"])}">前一天</a>' if vm["prev"] else "<span>前一天</span>"
    following = f'<a href="{url(vm,day=vm["next"])}">后一天</a>' if vm["next"] else "<span>后一天</span>"
    demo = ""
    if vm["demo"]:
        actor = "家人乙" if vm["actor"]=="家人甲" else "家人甲"
        links = "".join(f'<a aria-current="{str(k==vm["scenario"]).lower()}" href="{url(vm, scenario=k)}">{name}</a>'
                        for k,name in SCENARIOS.items() if k not in {"sos","help"} or "button" in plan)
        demo = f"""<section class="demo"><small>合成演练 · {safe(vm["actor"])} · 不拨号、不推送</small>
            <div class="row">{links}</div><div class="row"><a href="#devices">配置设备</a>
            <a href="{url(vm,actor=actor,day=vm['day'])}">切换为{actor}</a></div></section>"""
    tasks = "".join(task(vm, i) for i in vm["notices"])
    if tasks and not today:
        tasks = "<h2>仍待跟进 · 不限日期</h2>" + tasks
    if not tasks:
        tasks = '<a class="cta" href="#basis">查看记录依据</a>' if status=="gap" else '<a class="cta" href="#records">查看活动时间轴</a>'
    archive = ""
    if vm["done"]:
        archive = '<details><summary>已处理的事项</summary>'+"".join(task(vm,i) for i in vm["done"])+"</details>"
    r = vm["routine"]
    summary = (f'通常首条在 <b>{r["first"]}</b>，末条在 <b>{r["last"]}</b>。'
               if r["first"] else "符合条件的天数不足，暂不估算。")
    days = "".join(f'<li>{d["day"]}　{d["first"]} — {d["last"]}</li>' for d in r["samples"])
    count = len(vm["notices"])
    pending = f'<a class="jump" href="#tasks">{count} 件待跟进 ↓</a>' if count else ""
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
    <title>相伴在家 · {safe(vm["home"])}</title><link rel="stylesheet" href="/style.css"></head>
    <body id="top"><main class="{mode}">
    <section class="intro"><nav><a href="{url(vm)}" class="brand">
    <svg width="34" height="34" viewBox="0 0 36 36" fill="none" stroke="currentColor" stroke-width="2.5">
    <path d="M33 23A15 15 0 1 1 32 12M9 18l8-7 8 7v7h-6v-6h-4v6H9z"/><circle cx="32" cy="17" r="3" fill="#c77831" stroke="none"/></svg>
    <strong>相伴在家<small>CARE CIRCLE</small></strong></a>
    <a href="#devices">●　{preset if vm["demo"] else '观察来源'} ﹀</a></nav>
    <div class="meta">{'演练 · ' if vm["demo"] else ''}{day.month} 月 {day.day} 日 · {vm['as_of']+' 查看' if today else '历史记录'}　{pending}</div>
    <h1>{safe(title)}</h1><p>{safe(info)}</p>{room(vm)}</section>
    <section class="summary"><nav><a href="#records">{safe(area)}活动　›</a><a href="#basis">{coverage}　›</a></nav>
    <div class="numbers"><div>最近一次活动<b>{vm["latest"] or "—"}</b></div>
    <div>记录更新至<b>{vm["updated"] or "—"}</b></div></div>
    {axis(vm)}<p class="note">活动仅供参考，不能确认身份或是否平安。</p>
    <div id="tasks">{tasks}</div>{archive}{demo}</section>
    <section class="history"><h2>{vm["day"]} · {safe(vm["home"])}</h2>
    <nav>{previous}<a href="{url(vm)}">回到今天</a>{following}</nav>
    <a href="#records">按小时查看设备记录　›</a>
    <h2>近 7 天的活动习惯</h2>
    <p>{summary}</p><details><summary>所选日期之前，{r["count"]} 天符合条件</summary>
    <ul>{days}</ul><p>只取主要来源全天记录完整且首末活动相隔至少一小时的自然日。至少 3 天才显示首末时刻的中位数，不能据此判断起床或入睡。</p></details>
    <p class="note">仅供本机使用。接手与联系都由家人自行记录，系统不会自动呼救。</p></section>
    </main>{panels(vm)}</body></html>"""
