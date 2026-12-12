# SQL 与 `db` 模块

`db` 是唯一默认自动导入的模块（`sqlModule`，Spring bean `magicSqlModule`）。所有方法最终经 `BoundSql` 处理，同一套标记语义。

## 方法选择

按返回形态选最窄的方法：

| 需求 | 方法 | 返回 |
|---|---|---|
| 零到多行 | `db.select(sql[, params])` | `List<Map<String,Object>>` |
| 至多一行 | `db.selectOne(sql[, params])` | `Map` 或 `null` |
| 单行单列 | `db.selectValue(sql[, params])` | 任意标量 |
| 整数标量 | `db.selectInt(sql[, params])` | `Integer` |
| 分页 | `db.page(sql[, params])` | `{total, list}` |
| 插入 | `db.insert(sql[, primary][, params])` | 生成的主键 |
| 更新/删除 | `db.update(sql[, params])` | 受影响行数 |
| 批量 | `db.batchUpdate(sql, List<Object[]>[, batchSize])` | 受影响行数合计 |
| 存储过程 | `db.call(sql)` | 见“存储过程” |
| 事务 | `db.transaction(() => {...})` | 回调的返回值 |

`params` 是可选第二个参数（Map）。**传了它就只用它**：`BoundSql.init` 里 `bindParameters` 非空时 `varMap` 只来自它，脚本里的其它变量对 `#{}` 不可见。不传则用整个脚本变量表。

## 分页

```javascript
// 自动：从脚本上下文读 page / size，自动 count，自动包 {total, list}
return db.page("select id, name from users where status = #{status}");
```

- 分页参数名默认是 **`page` 和 `size`**（`MagicAPIProperties` 内部类 `Page` 的字段默认值 `page="page"`、`size="size"`），由 `DefaultPageProvider` 从上下文 `eval` 取值。**没有 `pageSize` 这个参数名**——传了会被忽略。
- 可改：`magic-api.page.page` / `magic-api.page.size` 是表达式名，`default-page`（默认 1）`default-size`（默认 10）是缺省值，`max-page-size`（默认 -1 不限）会截断。
- 页码从 1 开始，`offset = (page - 1) * size`。
- count 语句由方言自动生成：`select count(1) from ( <去掉 order by 的原句> ) count_`。所以**不要**自己写 `count` 再手拼 `limit`。
- 手动控制分页：`db.page(sql, limit, offset)`；自带 count：`db.page(countSql, sql)`。
- 分页结果的字段是 `total` 和 `list`（`PageResult`），位于 `data` 里。

## SQL 标记

`TextSqlNode.parseSql` 的处理顺序：`?{}` → `${}` → `#{}` → `@{}`。

| 标记 | 行为 | 用在 |
|---|---|---|
| `#{expr}` | 求值后生成 JDBC `?`，值另传。值为 `null` 生成 `?` 并绑 `null`；**值为集合/数组时展开成 N 个 `?`** | 所有值条件 |
| `?{条件, 片段}` | 条件是 MagicScript 表达式，真则保留片段（整个标记替换为片段内容），假则替换为空 | 可选谓词 |
| `${expr}` | 求值后 `String.valueOf` 直接拼进 SQL 文本。**不是绑定** | 仅代码控制的固定片段 |
| `@{name,type}` | 存储过程输出参数（`@{name(type),type}` 为 in-out） | `db.call` |
`#{}` 里可以写表达式，不限于变量名：`#{status != null ? status : 'a'}`。

**引号里的标记不会被解析**（`GenericTokenParser` 的 `skipStr` 对 `#{}`/`?{}` 为 true）。实测：

| 写法 | 结果 |
|---|---|
| `name like '%#{name}%'` | SQL 原样保留 `'%#{name}%'`，**没有绑定**，运行期查不到数据或报错 |
| `name like concat('%', #{name}, '%')` | `name like concat('%', ?, '%')`，参数 `w` |
| `#{n > 3 ? 'big' : 'small'}` | `?`，参数 `big` |
| `order by '${col}'` | `order by 'id desc'` — `${}` 在引号内**仍会**替换（`${}` 的 parser 关掉了 skipStr） |

空集合陷阱：

```javascript
// 错误：ids 为空集合时展开成 ()，SQL 直接语法错误
db.select("select * from t where id in (#{ids})");        // => where id in ()

// 正确写法一：条件片段
db.select("select * from t where 1 = 1 ?{ids != null && !ids.isEmpty(), and id in (#{ids})}");
```

`?{}` 的片段里可以有逗号，实测 `?{name != null, and name like concat('%', #{name}, '%')}` 正常输出；条件里写 `&&` 或 `and` 都行。片段里的 `and` 是 SQL 文本，不要和脚本的 `and` 混。

**空集合要 fail-closed。** 只写「空就不加条件」会让 `ids: []` 变成「查全表」——多数时候比报错更危险。加一条互斥分支返回 0 行：

```sql
<where>
  <if test="!ids.isEmpty()">and id in (#{ids})</if>
  <if test="ids.isEmpty()">and 1 = 2</if>
</where>
```

`#{集合}` 会自动展开成 N 个 `?`（实测 `[1,2]` → `in (?,?)`）。它在 `TextSqlNode` 与 XML 解析两条路径下行为一致，比 `<foreach>` 少一层拼接；`<foreach>` 只在需要 `index`、非 `in` 的拼接形态或自定义分隔符时才用。

## 动态 SQL 标签

`BoundSql.init` 的判定：SQL 文本里出现 `</where>`、`</if>`、`</trim>`、`</set>`、`</foreach>` 任一个，就走 `MybatisParser` 按 XML 解析，否则走 `TextSqlNode`。这意味着：

- **带标签的 SQL 必须是合法 XML 片段**。实测 `<if test="start != null">and a < #{start}</if>`、`a < 3`、`a > 3`、`a <= 3` 都能过：`escapeXml` 会把 `<` 后跟数字/引号/空白/`=`/`>`/`#`/`$`/`?`/`(` 的情况转成 `&lt;`。**但成对标签必须闭合**，否则 `DocumentBuilder` 解析失败，上层报 `MagicAPIException: SQL解析错误`。
- 实体写法 `&gt;=` 只在走 XML 解析时被还原；**纯 `TextSqlNode` 的 SQL 里写 `&gt;=` 会原样留在 SQL 里**（实测 `select * from t where a &gt;= ?`），数据库直接报语法错。所以只有脚本确实带 `<if>`/`<where>` 等标签时才用实体转义。
- 支持的标签**只有**：`<if test="...">`、`<elseif test="...">`、`<else>`、`<foreach>`、`<trim>`、`<set>`、`<where>`。
- `<choose>`、`<when>`、`<otherwise>`、`<bind>`、`<sql>`、`<include>` **不支持**，`MybatisParser` 抛 `UnsupportedOperationException`，上层包成 `MagicAPIException: SQL解析错误`。

`<if>` 的 `test` 是 MagicScript 表达式，支持 `and`/`or`：

```sql
select id, name from users
<where>
  <if test="name != null and name != ''">and name like concat('%', #{name}, '%')</if>
  <if test="status != null">and status = #{status}</if>
</where>
order by id desc
```

`<foreach>` 的属性：`collection`（求值结果必须是集合或数组，否则整节点被丢弃）、`item`、`index`、`open`（默认 `(`）、`close`（默认 `)`）、`separator`（默认 `,`）。**空集合不会丢节点**——实测空 List 输出 `where id in ()`。所以 `<foreach>` 必须外面包 `<if test="list != null and !list.isEmpty()">`。

`<where>` 会剥掉开头多余的 `AND`/`OR`，并且内容为空时整段消失（实测条件全假时 SQL 里 `where` 完全消失，不会留下悬空关键字）。`<set>` 会剥掉结尾多余逗号。`<trim>` 的 `prefixOverrides`/`suffixOverrides` 按 `|` 分隔、**大小写不敏感**（实现里统一转了大写）。

`?{}` 表达不了循环，`IN` 列表要么用 `#{集合}` 自动展开（需自己挡空集合），要么用 `<foreach>`。

## 标识符不能绑定

`#{}` 只生产 `?`，表名、列名、排序方向必须拼进 SQL。绝不能让用户输入直达这里：

```javascript
// 白名单映射，值只能是代码里写死的片段
var sortMap = { name: "name asc", oldest: "created_at asc", newest: "created_at desc" };
var orderBy = sortMap[sortField];
assert orderBy != null : 0, '不支持的排序字段';
return db.page("select id, name from users order by ${orderBy}");
```

用 `db.table` 时不用手写这个：`orderBy(column, sort)` 仍会把值当列名拼接，同样需要白名单；更稳妥的是把前端参数映射到固定列名。

## 单表 API：`db.table`

`db.table(name)` 返回 `NamedTable`，方法链内部用 `?` 绑定值，不需要写 SQL：

```javascript
return db.table('users')
    .columns('id', 'name')                       // 查询列；不写则 select *
    .exclude('deleted_flag')                     // 从结果里剔除该列
    .where()
        .eq('status', 1)
        .like('name', '%' + keyword + '%')
        .in('id', ids)                               // 空集合自动跳过，不会生成 in ()
        .eq(keyword != null, 'name', keyword)        // 第一个参数是条件，false 则不拼
    .orderByDesc('id')
    .page();
```

- `where()` 上的所有条件方法都有两套签名：`eq(column, value)` 和 `eq(condition, column, value)`。**可选条件用带 condition 的版本**，比 `<if>` 干净。
- 条件方法：`eq` `ne` `lt` `lte` `gt` `gte` `in` `notIn` `like` `notLike` `isNull` `isNotNull`；组合：`and()` `or()` `and(fn)` `and(condition, fn)`。
- 默认不过滤 null：`eq('status', null)` 生成 `status is null`。要"空值就不加条件"，用带 condition 的版本或 `.where().notNull()` / `.notBlank()`。
- 终结方法：`select()` `selectOne()` `page()` `page(limit, offset)` `count()` `exists()`。
- 写操作：`insert([data])` 返回主键、`update([data])` 返回行数、`save([data])` 主键有值则更新否则插入、`delete()`、`batchInsert(collection[, batchSize])`。
- `delete()` 无 where 时抛 `delete语句不能没有条件`，这是保护，不要绕过。
- 主键：`primary('id')`；`save` 必须设置主键。
- 逻辑删除：`delete()` 默认改走 `update`，把 `magic-api.crud.logic-delete-column`（默认 `is_valid`）设为 `logic-delete-value`（默认 `0`）。不想逻辑删除就不要用 `delete()`，写显式 SQL。

## 列名大小写

`magic-api.sql-column-case` 默认 `default` → **返回的 Map 键就是数据库列名**，`created_at` 不会变成 `createdAt`。

切换：`db.camel()` / `db.pascal()` / `db.lower()` / `db.upper()` / `db.normal()` / `db.columnCase(name)`。它们返回克隆后的模块，不影响全局：

```javascript
return db.camel().select("select id, created_at from users");
```

## 多数据源

`SQLModule.getDynamicAttribute(key)` 实现动态属性：`db.数据源名.方法(...)`。数据源在界面的「数据源」里按 `key` 配置，或通过工作台 API 写入。

```javascript
// 默认数据源
return db.select("select 1");

// 指定 key = fourth 的数据源，方法完全相同
return db.fourth.select("select id, name from users where id = #{id}");
db.fourth.update("update t set v = #{v} where id = #{id}");
db.fourth.transaction(() => { ... });
```

实测（H2 + HikariCP，魔改的多数据源脚本一次跑通）：

- `db.<key>.selectOne(...)` 返回 `{"1": 1}`，说明确实换了连接而非默认库。
- `select` / `update` / `insert` / `selectOne` / `transaction` 等都在切换后的 `SQLModule` 上可用。
- 数据源 key 不存在时抛「找不到数据源 xxx」，最终被包成 `code:-1`。
- **必须有一个连接池实现**：`DataSourceMagicDynamicRegistry.getDataSourceType` 依次尝试 `HikariDataSource`、`org.apache.tomcat.jdbc.pool.DataSource`、`org.apache.commons.dbcp2.BasicDataSource`，全部不在 classpath 时 `createDataSource` 抛 `IllegalArgumentException: Class must not be null`，注册失败只打日志——此时 `db.<key>` 报「找不到数据源」，看起来像配置问题，实际是缺依赖。Spring Boot 项目引入 `spring-boot-starter-jdbc`/`starter-web` 通常已带 HikariCP。
- 跨数据源**不在同一个事务里**：`db.transaction` 只覆盖它所在的那个 `db`（默认或某个 key）。

### 用 API 选项指定默认数据源

```json
{"name": "default_data_source", "value": "fourth"}
```

`RequestHandler` 读到后把它放进上下文，`SQLModule.getDynamicModule` 据此把 `db` 整体切到该数据源——脚本里就不用每次写 `db.fourth`。

## 缓存

```javascript
return db.cache('userCache').select("select * from users where id = #{id}");
return db.cache('userCache', 60000).page("select * from users");
```

- 第二个参数是 TTL（毫秒），不传用全局 `magic-api.cache.ttl`。
- 同一 `cacheName` 上的 `update`/`insert`/`batchUpdate` 会 `deleteCache(cacheName)`。**跨模块、跨接口的写入不会失效这份缓存**，写多读少的数据别缓存。
- 缓存 key 由 `buildSqlCacheKey(sql, params)` 生成，参数参与 key。
- 默认实现是 `DefaultSqlCache`（LRU + TTL，容量 `magic-api.cache.capacity`）。

## 事务

```javascript
return db.transaction(() => {
    var affected = db.update("update stock set qty = qty - #{qty} where id = #{id} and qty >= #{qty}");
    assert affected == 1 : 4001, '库存不足';
    return db.insert("insert into orders(user_id, goods_id, qty) values (#{userId}, #{goodsId}, #{qty})", 'id');
});
```

- 回调正常结束提交，抛异常回滚并重新抛出。
- **回调里不要 catch 掉数据库异常**——吞掉等于告诉事务"成功了"，会提交一半。
- 需要手动控制时用无参 `db.transaction()` 拿 `Transaction` 对象，自己 `commit()` / `rollback()`。
- 事务只覆盖同一个 `db` 实例、同一个数据源；跨数据源不在一个事务里。

## 存储过程

```javascript
return db.call("call p_sum(#{a}, @{total, int})");
```

`@{name,type}` 声明输出参数，类型取 `java.sql.Types` 常量名（大小写不敏感）；`@{name(value),type}` 是 in-out。返回 JDBC 驱动给的结果结构，具体形态按驱动验证。

## 审查清单

- 所有用户值走 `#{}` 或 `db.table` 的链式方法；`${}` 只出现于代码控制的固定片段。
- `IN` / `<foreach>` / `where().in(...)` 都挡住了空集合。
- 分页用 `db.page` / `page()`，没有手写 `count` + `limit`。
- 写操作检查影响行数；多步写入共享 `db.transaction`。
- 查询只取需要的列，没有 `select *`，大结果集有分页或上限。
- 没有依赖 `sql-column-case` 的默认值去猜键名——需要驼峰时显式 `db.camel()`。
- 缓存只用在允许短暂不一致的数据上。
