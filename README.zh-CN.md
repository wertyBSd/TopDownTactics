# Top-Down Tactics

[English](README.md) | [Русский](README.ru.md) | **简体中文**

一款俯视角的**机器人对战机器人**战术射击游戏。玩家不直接操纵角色，而是观看
Python 程序在单场比赛或循环赛中对抗；循环赛包含积分榜、比赛记录和冠军界面。

- 双方各有 3 或 5 名机器人；先赢 11 回合的一方获胜，最多 20 回合。
  第 10 回合后交换阵营；10:10 为平局。
- 1280×768 的意大利维罗纳风格地图，包括石板路、瓦屋顶、石墙、咖啡馆、
  喷泉、柏树和路灯。
- 不可穿透墙、可穿透墙、A/B 爆破点、安放与拆除炸弹。
- 类似反恐精英的经济系统：初始资金 $800；击杀、胜负、安放和拆除均有奖励；
  支持手枪、冲锋枪、步枪、AWP、防弹装备、HE、烟雾弹和闪光弹。
- 战争迷雾：每个机器人有独立的 110° 视野、墙体射线检测、烟雾遮挡、
  听觉和队友报告。
- 寻路考虑角色半径；卡住时尝试沿障碍物滑动。机器人可获取散布、命中概率和
  瞄准线上第一个墙体的信息。每名角色都有刀，并能察觉附近敌人。
- 机器人是可信代码，与游戏在同一进程中运行。任意队员出错或超时，整队判负。
- 循环赛按胜/平/负获得 3/1/0 分，以回合净胜数打破平分；支持调速并在
  `reports/` 保存记录。
- 以固定 60 Hz 确定性模拟，不受显示帧率和播放速度影响。窗口可缩放，
  镜头支持缩放和平移。

## 开发计划

项目侧重逻辑、数学、战术和创造力，而不只是反应速度。开发计划见
[PLAN.md](PLAN.md)。反作弊沙箱不在当前范围内。

## 安装

需要 Python 3.10+ 和 `pygame-ce`（已使用 Python 3.13 测试）。

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -r requirements.txt
```

`pygame-ce` 以 `pygame` 名称导入；不要同时安装经典 `pygame` 和 `pygame-ce`。

## 启动和操作

```bash
python main.py
```

启动画面从 `ui/assets/logo.png` 加载标志，显示两秒后淡出。菜单背景从
`ui/assets/menu_background.jpg` 加载，保持比例缩放并居中裁剪。任一文件无法
加载时会发出警告，并跳过标志或使用标准背景。

主菜单可选择单场比赛、循环赛或退出。右上角的旗帜用于切换英语（默认）、
俄语、简体中文、日语、德语、法语和西班牙语。选择保存在用户配置文件中：
Windows 使用 `%APPDATA%\TopDownTactics\settings.json`，其他系统使用
`$XDG_CONFIG_HOME/TopDownTactics/settings.json`（默认为
`~/.config/TopDownTactics/settings.json`）。中文和日文需要安装包含相应字符的
系统字体；找不到字体时会发出警告。控制台输出、报告和机器人自行编写的消息
不会翻译。

| 界面 | 操作 |
|---|---|
| 任意界面 | `F11`、`F` 或 `Alt+Enter`：全屏 |
| 菜单 | `Enter`：比赛；`T`：循环赛；`Esc`：退出 |
| 队伍选择 | 点击卡片；`M`：随机对手；`S`：队伍人数；`Enter`：开始 |
| 循环赛选择 | 点击行；全选/全不选；`S`：队伍人数；`Enter`：开始 |
| 队伍列表 | 滚轮、`PgUp`/`PgDn`、`Home`/`End` 或列表按钮：浏览所有队伍 |
| 比赛/循环赛 | `1`、`2`、`5`：播放速度；`0`：即时；`Space`：暂停；`Esc`：菜单 |
| 镜头 | 滚轮或 `+`/`-`：缩放；方向键或 `WASD`：平移；鼠标右键/中键拖动；`C`/`Home`：居中 |
| 单场比赛 | `R`：使用相同队伍和种子重新开始 |
| 循环赛 | `P`：保存记录；结束后 `Enter`：新循环赛 |

比赛以实时速度开始；调整速度只改变每帧计算的固定模拟步数。窗口启动时以普通
窗口形式最大化，保留窗口边框和任务栏，也可调整大小。逻辑画布为 1600×800，
保持比例，必要时显示黑边。比赛界面显示地图、目标、角色、生命、防弹装备、
武器、视野、射击、爆炸、比分、计时、阵容、击杀记录和聊天。右侧显示循环赛
积分榜与进度。镜头缩放不影响顶部栏和侧栏。

## 控制台模式

图形界面不是必需的；控制台模式适合调试机器人和持续集成。

```bash
python main.py --list-bots
python main.py --match my_bot ak_bot --size 5 --seed 42
python main.py --tournament
python main.py --tournament --teams my_bot,ak_bot,awp_bot --size 3
python main.py --bench-ladder random_bot greedy_bot turtle_bot rusher_bot --seed 42
```

| 参数 | 含义 |
|---|---|
| `--list-bots` | 列出队伍和加载错误 |
| `--match A B` | 运行一场比赛 |
| `--stuck-report [PATH]` | 为 `--match` 报告未取得进展的移动 |
| `--trace PATH` | 为 `--match` 保存 JSONL 观察和机器人响应 |
| `--verify-trace PATH` | 重放轨迹并验证观察与结果 |
| `--feedback-report TRACE` | 从已完成的记录生成本地分析包 |
| `--analyze-losses TRACE` | 流式生成失利回合报告 |
| `--tournament` | 运行循环赛 |
| `--tournament-maps PATH` | 用于循环赛或 GUI 选图/禁图的 JSON 地图池 |
| `--teams A,B,C` | 选择循环赛队伍 |
| `--size 3\|5` | 每队机器人数 |
| `--seed N` | 固定随机种子 |
| `--legacy-info` | GUI、比赛或循环赛使用旧信息模型 |
| `--mode bomb\|hostage\|vip` | 爆破（默认）、人质救援或 VIP 护送 |
| `--site-policy all\|random` | 使用所有爆破点或每回合随机启用一个 |
| `--team-separation` | 启用重叠队友的柔性分离 |
| `--bench A B` | 使用普通比赛比较两队，并交换阵营 |
| `--bench-ladder A B ...` | 比较所有选定队伍并建立共同 Elo 排名 |
| `--bench-seeds N` | 种子数量（默认 20） |
| `--bench-scenarios PATH` | 外部 JSON 场景集 |
| `--bench-suite` | 内置单挑、经济局、安包后、回防、进攻、佯攻、1v2 和 3v5 场景 |

控制台比赛无播放延迟；结束后输出结果和报告或记录文件路径。

使用 `--tournament-maps PATH` 时，队长轮流禁图直到剩下一张。地图池与
`--bench-scenarios` 格式相同，包括阵容和装备。没有 `map_veto` 的机器人根据
种子伪随机选择禁图；错误、超时或无效选择导致技术判负。记录包含选择、来源和
所选场景的 SHA-256。机器人接口见 [BOT_API_DOCS.md](BOT_API_DOCS.md)。

`--team-separation` 可用于 GUI、比赛、循环赛和基准测试，默认关闭。重叠的
队友每人以最高 40 px/s 的速度分开，不穿过墙体或火焰；强制移动会中断安包和
拆包。

`--match A B --stuck-report [PATH]` 创建新报告，默认路径为
`reports/stuck_report.md`，不覆盖现有文件。一次卡住事件是指移动指令持续至少
0.6 秒，且每个 tick 前进不足 0.05 px；报告不推断原因。

`--trace PATH` 创建新的 JSONL 文件，不覆盖已有文件。版本 1 的头部包含比赛
参数和初始地图；成对的 `call`/`return` 记录机器人观察、响应及调用后状态。
`world` 记录初始世界和每个 tick，包括随机数生成器与角色知识，但不保存机器人
内存和派生缓存。末尾 `result` 记录结果和错误。`--verify-trace PATH` 无需原
机器人即可重放，并以相同的引擎版本和设置检查世界快照、观察、调用顺序和结果。
创建错误以及调用期间的错误/超时可重放；调用之外较晚出现的异步超时可能无法
重放。中断的轨迹没有 `result`；机器人响应必须可序列化为 JSON。

GUI 的**设置**页面可选择自动本地记录：**关闭**（默认）、**机器人决策**
（精确观察、响应、运行状态和结果）或**完整回放**（另存每个世界时间步，
支持 `--verify-trace`）。锦标赛比赛记录可单独开关。文件保存在 `reports/`，
不会发送到外部。运行
`python main.py --feedback-report reports/match_....jsonl` 可生成本地 JSON
分析包。决策记录不含逐时间步世界快照，不能作为完整回放验证。
其中的 `duration_ms` 表示机器人方法本身的执行时间；反馈包会汇总
`update` 调用的平均值、p95 和最大值。结合移动指令与后续位置，可区分
决策缓慢和移动受阻。

`python main.py --analyze-losses reports\match_....jsonl` 在记录旁流式生成新的
`.losses.json`，不覆盖现有文件。回合结果与约每游戏秒采样的可疑事件分开；
不行动或移动无进展不能证明失利原因。中断的完整回放只统计最后快照中已完成的
回合，中断的决策记录则无法确定已完成的回合。`aegis_bot` 面向爆破模式；
安包后会分散防守、响应敌人脚步和枪声，并记住之前看到的炸弹位置和拆包声音。
队伍选点和防守位置随回合变化；能直接看见炸弹时，机器人可以坚守而不必冲向
拆包声音。机器人也会购买和使用 HE 手雷。
这不会泄露隐藏信息，也不能保证获胜；使用相同对手、种子及双方阵营比较改进。

`--mode hostage` 中，CT 从第一个目标点将人质护送至 CT 出生区；超时则 T 胜。
`--mode vip` 中，T 将选定的 VIP 护送至第一个目标点；VIP 死亡或超时则 CT 胜。
这两种模式均支持无界面和 GUI。机器人动作和可见性见
[BOT_API_DOCS.md](BOT_API_DOCS.md)。

例如，`python main.py --match my_bot ak_bot --mode hostage` 在无界面模式下
运行人质比赛；`python main.py --mode hostage` 打开该模式的 GUI。

## 基准测试和遥测

例如，`python main.py --bench my_bot ak_bot --seed 42` 对 20 个种子各运行
两场比赛，并保存 JSON 报告。胜率包含基于种子对的 95% bootstrap 区间；只有
一个种子时不计算区间。`greedy_bot` 追击可见敌人，`turtle_bot` 固守位置，
`scripted_strong_bot` 协调进攻点、分配防守并报告敌人。名称不代表经过证明的
强度，应单独测量。

每组队伍及每个场景均从 Elo 1500 开始，每场比赛后按 K=32 更新；单方技术判负
计入，双方同时判负不计入。报告包含 `elo_initial`、`elo_k`、`elo_matches`、
`summary[team].elo` 及每场前后的评分。不同运行和场景相互独立；比赛顺序影响
Elo。`--bench-ladder` 还跨队伍组合维护共同评分：`ratings` 为最终评分，
`pairings` 为各组合报告，`ladder_elo` 为比赛前后评分；队伍顺序会影响排名。
使用内置或外部场景集时，每个场景有独立排名。

普通胜率和结果包含技术判负。`clean_seed_pairs`、`clean_matches`、
`clean_win_rate` 和 `clean_win_rate_ci95` 在一对比赛中任一场出现错误、超时
或技术判负时排除整对；没有干净种子对时胜率为 `null`。

JSON 报告字段：

- 每队的 `decisions` 包含 `update` 调用的 `calls` 和 `duration_ms`，包括错误与
  超时。`decision_calls`、`decision_duration_ms` 和按调用加权的
  `decision_mean_ms` 为汇总；没有调用时均值为 `null`，且耗时受系统负载影响。
- `round_wins`、`spending_per_round_win` 和 `grenades_per_round_win` 分别为
  回合胜数、每胜所有成功消费及每胜所有投掷次数。它们包括未完成的比赛；
  没有胜利时比值为 `null`，也不能证明消费或投掷导致胜利。
- `planted_rounds`、`planted_round_wins` 和 `plant_conversion` 分别为已完成的
  进攻方安包回合数、其中获胜数及其比率。开局已安包的场景计入，未完成回合
  不计入；没有安包时比率为 `null`。
- `rounds_with_contact` 和 `first_contact_mean_seconds`：从实战阶段开始计时，
  记录存活机器人亲眼看到敌人的首次 `update`，单位为模拟秒。均值只覆盖已完成
  且有接触的回合，否则为 `null`；听觉和无线电不算视觉接触。
- `matches[].heatmaps`：各队在 40×24 网格中的 `[column, row, samples]`
  三元组。每名存活角色在实战阶段每个 tick 的移动和手雷处理后贡献一次，
  包括判负前尚未完成的回合。`position_samples` 为总数，
  `visited_zone_match_total` 为各场不重复单元数之和，
  `map_coverage_fraction_mean` 为全部 960 格（包括墙）中访问比例的平均值。
  网格和 tick 参数位于 `heatmap`。
- 补枪指击杀一名敌人，而该敌人在同一回合此前五个模拟秒内击杀了击杀者的队友。
  不推断距离或意图。`trade_kills`、`trade_deaths` 和 `trade_ratio` 包含判负前
  的事件；没有被补枪死亡时比率为 `null`。时间窗口记录在
  `trade_window_seconds`。
- `radio_attempted`、`radio_accepted`、`radio_rejected` 和 `radio_types`
  统计尝试及接受的消息，包括判负前的消息。接受不代表送达或被使用。
- `information_use_ratio` 和 `decision_quality` 为 `null`：仅凭动作无法确定
  使用了什么信息或哪个动作最优；决策质量留待未来版本。
- `matches[].economy_history` 为每个已开始的回合记录阵营、角色姓名以及购买
  前后（`before_buy`、`after_buy`）和奖励前后（`before_award`、`after_award`）
  的资金。角色顺序与队伍阵容一致；判负后缺失的奖励快照为 `null`。
- `matches[].bot_failures` 记录加载、构造、设置和调用失败的队伍、角色、方法和
  消息。比赛开始前回合、tick 和模拟时间为 `null`；若无法确定延迟超时的方法，
  方法为 `null`。异常详情可能包含 traceback。

## 场景和地图

使用 `--bench-scenarios C:\path\scenarios.json` 指定外部场景集，或使用
`python main.py --bench my_bot ak_bot --bench-suite --seed 42` 运行八个内置
场景：

- `duel`：A 点附近 1v1；`eco`：仅手枪、无防弹装备、不能购买。
- `post_plant`：A 点炸弹剩余 20 秒，3v3；`retake`：同样条件，2v3。
- `execute`：A 点附近 3v3 进攻防守；`fake`：A/B 分兵 3v3，两个点均可用。
  `fake` 不强制或评价佯攻意图。
- `1v2` 和 `3v5`：标准出生点的不对称阵容。

每个场景都是完整比赛，每回合重复初始条件；换边后队伍人数不变。场景集要求
爆破模式和 `--site-policy all`。

JSON 为包含 `format_version: 1` 和非空 `scenarios` 数组的对象。每个场景包含
唯一 `name`、24×40 的 `tiles`（0 地面、1 墙、2 可穿透墙）、
`attack_spawns` 和 `defense_spawns` 坐标数组，以及 `sites`。每个目标点有唯一
的大写拉丁字母 `name`、`pos: [x, y]` 和 `radius`。必须包含 A 和 B，可添加
其他点。坐标单位为像素，格子为 32 px；双方出生点数量必须足够。场景在开赛前
验证，每份报告包含 SHA-256。

可选字段：

- `levels`：24×40 的 0/1 网格，表示上层地面；下层仍在其下。
  `ladders` 包含如 `{"id":"stairs","lower":[c,r],"upper":[c,r]}` 的条目。
  普通移动不能离开上层；在梯口使用 `{"climb":"stairs"}`。
  `attack_spawn_levels` 和 `defense_spawn_levels` 指定出生楼层，目标点
  `level` 为 0 或 1，默认均为 0。`nav` 对应机器人的楼层，
  `Navigator.action` 可跨楼层寻路。刀、拾取和目标交互要求在同一楼层。门从
  指定楼层控制（默认 0）；关闭的门在投影上阻挡两层。GUI 显示上层平台、梯子和
  角色楼层号；重叠的上层角色会偏移显示并连线至实际位置。回放保留这些细节。
- `covers`，例如 `{"id":"pillar","cell":[21,2],"material":"support",
  "collapse_cells":[[22,2]]}`：支柱被摧毁后，列出的格子在两层均被阻塞，
  直到下一回合，并杀死与其相交的角色。炸弹、武器和人质移至同层最近的几何
  空闲格。坍塌格不能与爆破点或其他动态对象重叠；所有可能坍塌后，每个存在的
  楼层都必须保留空闲格。在诚实信息模型下，废墟和寻路变化仅在观察后公开。
- `team_sizes: {"attack":3,"defense":5}` 覆盖 `--size`，每个初始阵营 1–5 人。
  换边时人数随队伍保留，配对比赛交换优势；双方出生点列表都需容纳较大的队伍。
  实际人数记录在 `initial_side_sizes`。
- `planted_bomb: {"site":"A","pos":[x,y],"timer":20}` 使每回合从已安包状态
  开始，不发放安包奖励，计时在购买后开始。位置必须可到达且在目标点内；计时
  必须大于零且不超过正常值。仅支持爆破模式且启用所有目标点。
- `loadouts` 固定双方武器、弹药、备用弹药、防弹衣、头盔、资金和拆弹钳，例如
  `{"attack":{"weapon":"glock","ammo":3,"reserve":2,"armor":0,
  "helmet":false,"money":0,"defuse_kit":false},"defense":{"weapon":"p250",
  "ammo":5,"reserve":1,"armor":0,"helmet":false,"money":0,
  "defuse_kit":false}}`。双方必须提供所有字段，且值在游戏限制内。没有手雷或
  购买，但拾取和奖励仍有效。换边后装备随阵营；未指定时使用正常经济系统。
- `doors`，例如 `{"id":"door_1","cell":[21,2],"state":"closed"}`：格子必须
  为空；状态为 `open`（默认）或 `closed`。可选 `kind` 为 `door`（默认）或
  `window`；关闭的窗允许视线和子弹通过，但阻挡移动。门每回合重置，仅属于
  当前比赛。
- 其他 `covers` 包括 `{"id":"crate","cell":[21,2],"material":"wood"}`；
  支持 `wood`、`plaster`、`barrel`、`gas` 和 `alarm`。桶和煤气罐会爆炸，
  警报器会发声。动态对象的 ID 和格子必须唯一，对象每回合重置。

`--site-policy random` 每回合可复现地选择一个启用的爆破点，并写入结果。将
标准地图保存为外部场景：

```python
import json
from pathlib import Path
from engine.map import GameMap

m = GameMap()
scenario = {
    "name": "standard",
    "tiles": m.tiles,
    "attack_spawns": m.attack_spawns,
    "defense_spawns": m.defense_spawns,
    "sites": [{"name": s.name, "pos": s.pos, "radius": s.radius} for s in m.sites],
}
Path("scenarios.json").write_text(json.dumps({
    "format_version": 1, "scenarios": [scenario],
}), encoding="utf-8")
```

## 编写机器人

`bots/` 中每个 `.py` 文件代表一支队伍，队名取自文件名。最小示例：

```python
from engine import bot_api as api


class Bot:
    def update(self, state):
        enemy = api.closest_enemy(state)
        if enemy is None:
            return {"move": (0.0, 0.0)}
        return {"aim": enemy["pos"], "shoot": True}
```

生命周期、观察、动作、辅助函数、经济、武器、手雷、示例和限制见
[BOT_API_DOCS.md](BOT_API_DOCS.md)。带注释的 `bots/template_bot.py` 不会被
加载器作为队伍；将自己的文件放在内置队伍旁即可在菜单和循环赛中使用。

`update` 每秒约调用 20 次，每次决策限制为 50 ms；`setup`、`buy_intent`、
`on_round_start` 和 `buy` 限制为一秒。任意实例导入、构造或调用错误或超时，
其队伍判负，原因会被记录和报告。双方加载失败或同一 tick 失败时双方判负、
均得零分，回合比分保持原样。空动作或水平差不是错误。机器人与引擎没有隔离，
只运行可信代码。

## 结构和测试

```text
main.py          GUI 和控制台入口
engine/          模拟、地图、物理、战斗、经济、机器人、循环赛
ui/              界面、渲染、城市图形、翻译、资源
bots/            内置和用户机器队伍
tests/           unittest 测试集
logs/            机器人错误日志
reports/         比赛、基准测试和循环赛报告
BOT_API_DOCS.md  机器人 API 文档
PLAN.md          开发计划
```

`engine/` 包含 `config.py`（平衡与限制）、`geometry.py`（向量与交点）、
`map.py`（地图、视线、烟雾和寻路）、`physics.py`（移动与碰撞）、
`weapons.py`、`entities.py`、`combat.py`、`economy.py`、`round.py`、
`state.py`（机器人观察）、`sandbox.py`（超时、错误与日志，不提供隔离）、
`loader.py`、`bot_api.py`、`match.py` 和 `tournament.py`。`ui/` 中，
`app.py` 处理菜单和输入，`city.py` 绘制维罗纳，`renderer.py` 绘制比赛、
循环赛、HUD 和镜头。

`engine` 不导入 `pygame`，模拟可在无显示环境运行；UI 仅处理输入和渲染。
一个 tick 始终为 1/60 秒，城市装饰不影响碰撞、射线检测或目标位置。比赛使用
`random.Random(seed)` 生成战斗随机数；动作优先级根据种子、回合和 tick 独立计算，
确定性地改变双方优先级，但同一 tick 内仍依次执行动作。双方相同编号的队员在相同
tick 作决策。机器人在 `setup` 中获得种子，应使用自己的种子随机数生成器。
相同种子和动作产生相同比赛。循环赛种子为
`seed + index * 7919`。

```bash
python -m unittest discover -s tests -t .
```

测试覆盖几何、可见性、寻路、物理、战斗、手雷、经济、回合、机器人加载及
失败、循环赛、确定性、机器人 API 和 UI。UI 测试需要 `pygame-ce`；无显示
环境可使用 SDL 的 dummy 视频驱动。

## 报告和故障排查

- `reports/match_YYYYmmdd_HHMMSS.txt`：控制台比赛结果和回合。
- `reports/tournament_YYYYmmdd_HHMMSS.txt`：赛程、积分榜、规则和冠军；
  决赛后自动保存，也可在界面中按 `P` 保存。
- `logs/bot_errors.log`：机器人导入、构造、方法和超时错误；需要时创建。

| 问题 | 解决方法 |
|---|---|
| `ModuleNotFoundError: pygame` | 运行 `pip install -r requirements.txt`。 |
| 加载的队伍少于两支 | 在 `bots/` 中至少添加两个包含 `Bot` 类的 `.py` 文件。 |
| Windows 控制台文字显示错误 | 使用 Windows Terminal 或 `chcp 65001`。 |
| 技术判负 | 在 `logs/bot_errors.log` 中检查加载错误、异常或超时。 |
| 比赛无法复现 | 机器人不要使用全局 `random` 或真实时间；使用 `setup` 提供的种子。 |
| 窗口超出屏幕 | 调整窗口或按 `F11`；界面自动缩放。 |
| 中文或日文字符缺失 | 安装合适的 CJK 系统字体并重新启动。 |

这是一个使用 Python 编写的教学项目，唯一外部运行时依赖为 `pygame-ce`。
