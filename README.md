# magic-api-scripts-skill

A Copilot/Claude skill for magic-api 2.x: writing MagicScript scripts **and** operating the platform (create / update / maintain APIs over its HTTP workbench API).

`SKILL.md` is the entry point. It organises the skill around one lifecycle — 探活 → 设计契约 → 写脚本 → 落库 → 验证 → 迭代 → 维护 — because script authoring is a *step inside* platform operation, not a sibling of it. It also carries 15 high-frequency mistakes with the symptom each produces when run. Details live in `references/`:

| 文件 | 内容 |
|---|---|
| `syntax.md` | MagicScript 语法、与 JS 的差异、类型字面量、`::` 转换、集合方法矩阵、null/越界行为 |
| `context-and-result.md` | 脚本上下文变量、模块导入、返回值包装、`exit`/`assert`/code 语义 |
| `sql-and-db.md` | `db` 模块方法、SQL 标记、动态标签、分页/缓存/多数据源/单表 API、事务 |
| `patterns.md` | 可复制的完整脚本：分页查询、事务写入、动态报表、出站 HTTP、跨脚本调用 |
| `workbench-api.md` | 用 HTTP 建/改/删/迁移/锁定/搜索/导出；请求体加密、错误码、函数调用约定 |

Plus one tool:

| 文件 | 用途 |
|---|---|
| `scripts/magic_api_client.py` | 零依赖 CLI，覆盖上述全部平台操作步骤 |

## 依据

- 版本：magic-api `2.2.2`，magic-script `1.9.0`。
- 源码：`RequestHandler`、`ResultProvider`、`SQLModule`、`BoundSql`、`TextSqlNode`、`MybatisParser`、`NamedTable`、`Where`、`MagicModuleConfiguration`、`MagicAPIAutoConfiguration`、`MagicAPIProperties`；magic-script 的 `Parser`、`Tokenizer`、`ClassConverter`、`BooleanLiteral`、`OperatorHandle`、`JavaReflection`、`StreamExtension`、`ObjectConvertExtension`。
- 实测：`verify/` 下的回归脚本直接跑两个 jar，覆盖文档里所有标「实测」的结论。

## 复跑验证

```bash
bash verify/run.sh              # 语法与 SQL：50 条断言
python3 verify/workbench_e2e.py # 平台协议：29 条，起真实实例
python3 verify/client_e2e.py    # 客户端生命周期：28 条
```

- `run.sh` 从 Maven Central 拉两个 jar，编译 `Verify.java`，逐条断言语法与 SQL 行为。
- `workbench_e2e.py` 用 Maven 临时建一个 Spring Boot 工程，起真实 magic-api 实例，通过裸 HTTP 走完建分组 → 建接口 → 调用 → 改 → 锁定 → 迁移 → 函数脚本 → 搜索 → 删除 → 多数据源。
- `client_e2e.py` 同样起真实实例，但走 `magic_api_client.py` 的公开接口，验证工具本身的行为。

有 FAIL 时退出码为 1。换版本后重跑，就知道文档哪几条过期了。
