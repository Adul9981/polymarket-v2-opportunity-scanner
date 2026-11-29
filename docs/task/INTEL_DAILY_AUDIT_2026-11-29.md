# 2026-11-29 电竞情报日终审计

审计时间：2026-11-30 01:20 北京时间

范围：2026-11-29 北京时间比赛日，8 场 CS2

结论：赛果、赔率覆盖、节点结构、虎扑评分和最终赛果条均已闭环；2 场因共源切片被隔离，不用于交易判断。

## 赛果交叉

Polymarket 结算与虎扑比分 8/8 一致。

| 比赛 | 虎扑 / Polymarket |
| --- | --- |
| NIP vs MIBR | NIP 1–0 MIBR |
| 100 Thieves vs Nemiga | 100 Thieves 0–1 Nemiga |
| Natus Vincere vs Liquid | Natus Vincere 1–0 Liquid |
| TheMongolz vs FlyQuest | TheMongolz 1–0 FlyQuest |
| Eternal Fire vs Lynn Vision | Eternal Fire 2–0 Lynn Vision |
| G2 vs THE ONE | G2 2–0 THE ONE |
| Imperial vs PVISION | Imperial 1–2 PVISION |
| FUT Esports vs Astralis | FUT Esports 2–0 Astralis |

## 节点与评分

- 8/8 场有赛前页和整场复盘页。
- 按实际系列比分生成 13 个小局，共 39 个 BP / 局中 / 局末节点；没有为 2–0 或 BO1 比赛伪造未发生的下一局。
- 13/13 个局中节点有虎扑评分、核心情报速览和最终赛果条。
- 节点总数 55；缺失节点、比分错配、缺失评分、缺失速览卡均为 0。
- Imperial vs PVISION 整场复盘已按 G3 真实结束时间重切，使用 22,539 条切片，不再用跨到赛后的 27,114 条宽窗口。

## 赔率覆盖

- 8/8 场整场盘都有 Polymarket CLOB 分钟级双边价格。
- 比赛窗口内每侧 48–187 个分钟采样点，中位间隔 59–61 秒。
- 最大采样间隔 89–197 秒，没有形成持续断线；每侧记录到 21–63 个不同价位，能反映赛内变化。
- 赛前快照 `2026-11-29T03:47:36Z` 共 43 场有效赔率、0 错误、8/8 CS2 完整选手数据；该快照中 8/8 赛前热门最终获胜。
- 形态决策台采用静态页面 + `pattern_decision_live.json` 增量刷新；最近快照为 `2026-11-30T01:28:28+08:00`，当前 7 场、23 个市场、0 错误。11/29 的 8 场已完成分钟价格仍在持久缓存中，页面壳文件时间不是赔率冻结时间。

## 异常与处置

- `100 Thieves vs Nemiga` 与 `NIP vs MIBR` 的 BP、局中、局末、局势切片逐字节相同。
- 两场共 10 个页面已标记 `shared_source` 和“数据隔离告警”，使用状态为 `quarantined_for_trading`。
- 两场赛果仍可采用 Polymarket / 虎扑交叉结果，但弹幕结论不能证明只属于本场，不能据此交易。
- 共源根因是 CS2 少量固定直播间同时承载多场比赛，当前还没有可靠的“直播源 -> 单场比赛”自动归属；本次只修复了检测、可见告警和防重复发布。
- 节点生成流水线已接入共源审计，后续重新生成节点后会再次自动隔离，无需人工记得补跑。
- 自动审计回扫时还发现 11/28 有 4 场比赛的 `situation` 切片两两相同，已同步加上隔离告警；这些页面是历史页，不影响 11/29 的 8 场节点结构核验。

## 发布状态

- 历史库已恢复规范队名：`G2 vs THE ONE`、`Imperial vs PVISION`。
- 今日页保留 8 场 11/29 比赛入口。
- 线上发布后检查导航、最终赛果条、核心速览和隔离告警均保留。
