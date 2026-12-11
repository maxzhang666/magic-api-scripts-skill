# SQL、事务与数据安全

## 数据库操作选择

按返回形态选择最窄操作：

| 需求 | 操作 | 返回形态 |
| --- | --- | --- |
| 零到多行 | `db.select(sql[, params])` | 行映射列表 |
| 至多一行 | `db.selectOne(sql[, params])` | 行映射或 `null` |
| 单个标量 | `db.selectValue(sql[, params])` | 标量 |
| 整数标量 | `db.selectInt(sql[, params])` | 整数 |
| 统计条数 | `db.count(sql[, params])` | 整数 |
| 插入 | `db.insert(sql[, primary][, params])` | 生成主键 |
| 更新/删除 | `db.update(sql[, params])` | 影响行数 |
| 分页 | `db.page(...)` | 配置的分页结果 |

方法有多个重载，尤其 `insert`、`page` 按位置传参时容易歧义。复杂调用先查编辑器补全的具体签名。避免 `select *`、无界查询、可能为空的写操作条件。

## SQL 标记

本仓库 `TextSqlNode` 对普通 SQL 文本依次处理 `?{...}` 条件片段、`${...}` 字符串拼接和 `#{...}` JDBC 绑定参数。表达式从当前脚本变量或显式参数映射中求值。

| 标记 | 行为 | 建议 |
| --- | --- | --- |
| `#{expression}` | 求值并生成 JDBC `?` 占位符；集合会展开为多个占位符，值另行传给 JDBC。 | 值参数首选；不要给标记额外加 SQL 引号。明确集合为空时的 SQL 行为。 |
| `?{condition, sql fragment}` | 执行 MagicScript 表达式，条件为真时保留后续 SQL 片段。 | 用于可选谓词；验证空格和 `AND`/`OR` 拼接。 |
| `${expression}` | 求值后直接拼进 SQL 文本。 | 不是参数绑定；严禁放入请求数据。仅可用于不能绑定的标识符，并通过严格白名单映射到固定片段。 |
| `@{...}` | 构造存储过程场景下支持的输出或输入/输出参数。 | 高级功能；精确类型/名称语法及 JDBC 驱动支持需单独验证。 |

绑定值示例：

```javascript
return db.select("select id, name from users where status = #{status} and id = #{id}");
```

条件谓词示例：

```javascript
return db.select(
    "select id, name from users where 1 = 1 ?{status != null, and status = #{status}}"
);
```

本仓库的动态 SQL XML 解析器支持 `<if>`、`<foreach>`、`<trim>`、`<set>` 和 `<where>`；`<if>` 支持 `<else>`/`<elseif>` 分支。不支持任意 MyBatis 标签，例如 `<choose>`、`<bind>` 会作为未知标签失败。`<foreach>` 集合必须求值为数组或集合；渲染过程中设置 `item`，可选设置 `index`。在 `IN (...)` 等场景中必须处理空/null 集合。

## 标识符白名单

绑定参数用于值，不能代替表名、列名或排序方向。禁止直接拼接用户选择：

```javascript
var sortSql = "created_at desc";
if (sort == "name") {
    sortSql = "name asc";
} else if (sort == "oldest") {
    sortSql = "created_at asc";
}
return db.select("select id, name from users order by ${sortSql}");
```

`sortSql` 必须只可能是代码中固定的有限片段。如果无效选项应该报错而非回退到默认值，使用项目已有的校验/异常契约，不要静默吞掉输入错误。动态 SQL 片段只能由预期固定模板构成。

## 事务与副作用

`db.transaction(function)` 在回调正常结束后提交；回调抛出异常时回滚并重新抛出。需要原子性的数据库操作放入同一个回调。不要在回调内部捕获并吞掉数据库异常，否则事务会被当作成功路径提交。

```javascript
return db.transaction(() => {
    db.update("update accounts set status = #{status} where id = #{id}");
    return db.selectOne("select id, status from accounts where id = #{id}");
});
```

上例用于说明事务边界与绑定参数，不规定统一错误响应。若业务要求在影响行数不符时中止事务，先确认目标版本支持的异常语法及 magic-api 错误包装，再按项目已有约定实现；不要捕获后吞掉该错误。

## 审查清单

- 所有用户值都使用 `#{...}` 或显式参数映射。
- `${...}` 不存在；若存在，其来源为有限、代码控制的白名单。
- 可选条件在输入为空时仍组成有效 SQL。
- `IN`/`foreach` 空集合有明确处理。
- 写操作谓词足够精确；正确性依赖更新成功时检查影响行数。
- 查询只选择必要列，并有合理边界或分页。
- 多步写操作共享事务，异常没有被吞掉。
- 不对需即时反映写入或按用户授权变化的数据启用不合适的 SQL 缓存。
