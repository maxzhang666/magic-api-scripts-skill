# magic-api-scripts-skill

A Copilot/Claude skill for magic-api: writing MagicScript scripts **and** operating the platform (create / update / maintain APIs over its HTTP workbench API). Platform operations cover 1.x and 2.2.2 (higher versions are treated as 2.2.2); script knowledge is verified on 2.2.2 / magic-script 1.9.0.

`SKILL.md` is the entry point. It organises the skill around one lifecycle — 探活 → 设计契约 → 写脚本 → 落库 → 验证 → 迭代 → 维护 — because script authoring is a *step inside* platform operation, not a sibling of it. It also carries 15 high-frequency mistakes with the symptom each produces when run. Details live in `references/`:

| 文件 | 内容 |
|---|---|
| `syntax.md` | MagicScript 语法、与 JS 的差异、类型字面量、`::` 转换、集合方法矩阵、null/越界行为 |
| `context-and-result.md` | 脚本上下文变量、模块导入、返回值包装、`exit`/`assert`/code 语义 |
| `sql-and-db.md` | `db` 模块方法、SQL 标记、动态标签、分页/缓存/多数据源/单表 API、事务 |
| `patterns.md` | 可复制的完整脚本：分页查询、事务写入、动态报表、出站 HTTP、跨脚本调用 |
| `workbench-api.md` | 工作台 API 总册：先认版本、请求体加密、实体结构、接口清单、错误码、函数调用约定（以 2.2.2 为基准） |
| `workbench-api-1x.md` | 1.x 分册：`/group/*` 与 `/save` 这套接口、`option` 是字符串、服务端的两个「假成功」 |
| `workbench-api-newer.md` | 高于 2.2.2 的版本：只有两处协议差异（明文 JSON 保存、动作接口仍要参数），外加 `/backup*` `/reload` `/console` |
| `compat-probe.md` | 兼容性探针：换部署后逐条语法自证，怎么跑、四种判定、结果怎么读 |
| `runtime-surface.md` | `/classes` 只读枚举：部署真实有哪些模块、签名怎么查、自定义模块（`file`/`amazon`/`cache`/`JsonConfig`）实测清单 |

Plus one tool:

| 文件 | 用途 |
|---|---|
| `scripts/magic_api_guard.py` | 零依赖 CLI，**唯一写入口**：写操作先出预览与摘要，批准后才执行；删/锁/调用接口需 `--mode destroy`；`--allow-group` 限定写入范围；写审计日志 |
| `scripts/magic_api_client.py` | 底层实现 + 只读 CLI（`login`/`config`/`tree`/`show`/`search`），按 `config.json` 的版本区分 1.x 与 2.2.2（更高的版本按 2.2.2 处理）；写函数无一次性授权码时直接拒绝 |

## 依据

- 版本：脚本侧 magic-api `2.2.2`，magic-script `1.9.0`；平台操作另覆盖 magic-api `1.7.5` 的工作台接口；高于 `2.2.2` 的版本按 `2.2.2` 处理，只有保存编码等少数点位按实测差异走。
- 源码：`RequestHandler`、`ResultProvider`、`SQLModule`、`BoundSql`、`TextSqlNode`、`MybatisParser`、`NamedTable`、`Where`、`MagicModuleConfiguration`、`MagicAPIAutoConfiguration`、`MagicAPIProperties`；magic-script 的 `Parser`、`Tokenizer`、`ClassConverter`、`BooleanLiteral`、`OperatorHandle`、`JavaReflection`、`StreamExtension`、`ObjectConvertExtension`。
- 实测：`verify/` 下的回归脚本直接跑两个 jar，覆盖文档里所有标「实测」的结论。

## 复跑验证

```bash
bash verify/run.sh              # 语法与 SQL：59 条断言
python3 verify/workbench_e2e.py # 平台协议：29 条，起真实实例
python3 verify/client_protocol.py # 协议分发：39 条，不起实例
python3 verify/guard_test.py    # 门禁、探针、classes：67 条，不起实例
python3 verify/client_e2e.py    # 客户端生命周期：39 条（2.2.2）
MAGIC_API_VERSION=1.7.5 python3 verify/client_e2e.py   # 同一流程跑 1.x：40 条
```

- `run.sh` 从 Maven Central 拉两个 jar，编译 `Verify.java`，逐条断言语法与 SQL 行为。
- `workbench_e2e.py` 用 Maven 临时建一个 Spring Boot 工程，起真实 magic-api 实例，通过裸 HTTP 走完建分组 → 建接口 → 调用 → 改 → 锁定 → 迁移 → 函数脚本 → 搜索 → 删除 → 多数据源。
- `client_protocol.py` 不起实例，把 HTTP 层换成记录器，断言每个命令在 1.x、2.2.2 与高于 2.2.2 的部署下发出的路径、Content-Type 和 body 形状（高版本没有可起的 jar，写请求只能这样锁住）。
- `client_e2e.py` 起真实实例（`web`、`prefix` 用非默认值），走 `magic_api_client.py` 的公开接口，验证工具本身的行为。

有 FAIL 时退出码为 1。换版本后重跑，就知道文档哪几条过期了。
