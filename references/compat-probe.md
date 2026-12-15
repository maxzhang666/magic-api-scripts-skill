# 兼容性探针：让目标部署自己证明语法

skill 里的语法结论来自 `magic-script 1.9.0`。目标部署带的版本可能不同(见过 `1.6.4`),也可能被二开。**不要靠猜**——跑一次探针,让部署自己回答。

## 为什么不写成一个脚本

MagicScript 是整体解析的:一个构造语法不支持,整个脚本在**解析期**就失败,测不出「哪条不行」。所以探针是**每个构造一个微接口**,逐个 建 → 调 → 删。

这也是它属于 `destroy` 级的原因:它会真的执行脚本,并新建/删除临时接口。

## 怎么跑

```bash
# 1) 出预览 + 摘要（不执行）
python3 scripts/magic_api_guard.py --mode destroy probe --group /sandbox

# 2) 用户确认后，把摘要加回去
python3 scripts/magic_api_guard.py --mode destroy probe --group /sandbox \
        --approve <摘要> --allow-group /sandbox
```

`--group` 指到自己的沙箱分组。探针不会碰分组外的东西,跑完自己删临时接口;删不掉(账号无删除权限)时会把它们改成 `exit 0, '…待清理'` 再报出来。

## 判定列

| 状态 | 含义 |
|---|---|
| 一致 | 返回值与 1.9.0 实测值相同,可以按 skill 的写法用 |
| 不同 | 跑通了但结果不同(类型转换、默认值、扩展方法等语义差异)——**以本部署为准**,相关结论要改 |
| 运行错 | 落库成功但运行报错,典型是运行时缺模块或方法不存在 |
| 被拒 | 保存阶段就被拒,通常是不支持的语法(解析期失败) |
| 异常 | 返回不是 JSON,通常是网关或平台异常 |

## 覆盖的构造

`int_conv`、`int_conv_default`（`::int` 与带默认值）、`optional_chain`（`?.`）、`decimal_literal`（`9.9m`）、`try_catch`、`for_index_item`（`for(i,v in list)`）、`range_loop`、`lambda`、`import_java`、`string_ext`、`exit_code`（`exit 400`）、`assert_ok`、`multi_line_str`（`"""`）、`map_spread`（`{...m, b:2}`）。

## 已确认的行为

`magic-script 1.6.4` 与 `1.9.0` 在上面这 14 个构造上**行为一致**（同一套 `PROBES`，两个版本各跑一次）。所以对 1.6.4 的部署，`syntax.md` 里这 14 条可以直接用；没有覆盖到的语法仍按 `syntax.md`「不确定语法的决策流程」处理。

新版本（含二开）一律重跑，不要继承这条结论。

## 加新的构造

在 `scripts/magic_api_guard.py` 的 `PROBES` 里加一条 `(名字, 脚本, 期望值)`,期望值先在你确认过的版本上跑出来再填。别把期望值写成「看起来应该是什么」——那样探针只会复述假设。
