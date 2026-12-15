# 可复用模式

每个模板都是完整脚本。改它之前先确认顶部的假设仍成立。

模板按 MySQL 语法写（`concat`、`limit` 由方言生成）。SQL Server 下按 [sql-and-db](sql-and-db.md)「读不加锁」给每个读的表引用加 `WITH (NOLOCK)`，第 2 节事务里的读除外。

---

## 1. 分页查询（可选筛选）

假设：表 `users(id, name, status, created_at)`；筛选参数 `name`、`status`、`createdAtStart`、`createdAtEnd` 是 API 参数（不是 `body` 字段）；分页用平台默认的 `page` / `size`。

```javascript
// 用 <where> + <if>：条件全假时 where 整段消失（实测），不会留下悬空的 and
var sql = """
select id, name, status, created_at
from users
<where>
  <if test="name != null and name != ''">
    and name like concat('%', #{name}, '%')
  </if>
  <if test="status != null">
    and status = #{status}
  </if>
  <if test="createdAtStart != null and createdAtStart != ''">
    and created_at &gt;= #{createdAtStart}
  </if>
  <if test="createdAtEnd != null and createdAtEnd != ''">
    and created_at &lt;= #{createdAtEnd}
  </if>
</where>
order by id desc
""";

// 不传第二个参数：让 #{...} 直接读脚本变量表，不需要再手工维护 params Map
return db.page(sql);
```

要点：

- `db.page` 自动从上下文取 `page`/`size`（默认值就是这两个名字）、自动 count、自动返回 `{total, list}`。不要自己写 `count` + `limit`。
- `db.page` / `db.select` 的第二个参数是可选 `params` Map。**传了它就只用它**（`BoundSql.init`），脚本里的其它变量对 `#{}` 不可见。除非要覆盖同名变量，不要传。
- 带标签的 SQL 走 XML 解析，`<` / `>` 写成 `&lt;` / `&gt;` 最稳。
- 条件分支也可以写成 `?{...}` 或 `db.table` 链式调用，见 [sql-and-db.md](sql-and-db.md)。

---

## 2. 事务写入（下单）

假设：`t_goods(id, stock, price)`、`t_order(id, user_id, goods_id, qty, total_amount)`，`id` 自增，`total_amount` 是 `DECIMAL(18,2)`；`userId`、`goodsId`、`qty` 是 API 参数。

```javascript
assert userId != null : 0, 'userId 不能为空';
assert goodsId != null : 0, 'goodsId 不能为空';
assert qty != null && qty::int(0) > 0 : 0, 'qty 必须为正整数';

// 先转 int：参数可能是 BigDecimal/String，直接参与乘法会把金额拖成浮点
var buyQty = qty::int;

return db.transaction(() => {
    // 原子扣减：一条 update 同时完成"校验 + 扣减"，并发下不会超卖
    var affected = db.update(
        "update t_goods set stock = stock - #{buyQty} where id = #{goodsId} and stock >= #{buyQty}"
    );
    assert affected == 1 : 4001, '库存不足或商品不存在', { goodsId: goodsId };

    // 此时该行已被本事务锁定，读到的是扣减后的同一版本
    var goods = db.selectOne("select id, price from t_goods where id = #{goodsId}");
    assert goods != null : 4001, '库存不足或商品不存在', { goodsId: goodsId };

    // 金额：BigDecimal 乘法，不经过 double
    var totalAmount = goods.price.asDecimal() * buyQty;   // BigDecimal，不经过 double

    // insert 直接返回生成的主键
    var orderId = db.insert(
        "insert into t_order(user_id, goods_id, qty, total_amount) values (#{userId}, #{goodsId}, #{buyQty}, #{totalAmount})",
        "id"
    );

    return { orderId: orderId, goodsId: goodsId, qty: buyQty, totalAmount: totalAmount };
});
```

要点：

- **事务边界**是整个回调：扣减、读价、写订单同数据源同连接；正常结束提交，抛异常回滚并重抛。只覆盖同一个 `db` 实例/数据源，跨库不在一个事务里。
- 用「带条件的 update」做库存判断，不要 `select` 出来再判断——两条语句之间有并发窗口，会超卖。
- **业务失败不用 HTTP 状态码**：`assert 条件 : code, msg[, data]` 或 `exit code, msg[, data]`，平台包成 `{code, message, data}`，HTTP 仍 200。`code 0` 留给参数校验，业务码（如 `4001`）由项目约定，不要复用 `1`/`-1`。`MagicExitException` 不能被脚本的 `try/catch` 吞掉，所以事务里用它做拒绝必然回滚。
- `insert` 直接返回主键（第二个参数是主键列名，不写默认 `id`）。**不要**插入后再 `select ... where 业务单号 = ...` 查回来。
- 回调里不要 `catch` 数据库异常；要记日志就 `log.error` 后 `throw`。
- 写操作检查影响行数（`affected == 1`），不要“执行过就算成功”。
- 事务里决定写入的读（这里读价格、查库存）**不加 `NOLOCK`**，即使是 SQL Server。脏读到别人未提交的数据再据此下单，就是错单。

金额写法：`9.9M` 是 BigDecimal 字面量，**全程不让金额落到 `double`/`float`**。`goods.price.asDecimal()` 显式转成 BigDecimal（`::decimal` **不存在**，实测返回 `null`，会在乘法处炸「运算不支持 (Integer,null)」）。`BigDecimal * Integer` 实测得到 BigDecimal，不需要额外抬类型。结果以 `?` 绑定写入 `DECIMAL` 列，小数位由列定义处理；确需先舍入用 `totalAmount.setScale(2, 2)`（第二个参数是 `RoundingMode` 的序号，`2` = HALF_UP）。

## 3. 动态报表 SQL

假设：`keyword`（可选，模糊匹配）、`userIds`（可选数组）、`sortField`/`sortOrder`（排序）都是 API 参数。

```javascript
// 列名白名单：key 是前端能传的值，value 是代码里写死的列名
var sortColumns = { id: "u.id", name: "u.name", newest: "u.created_at", orders: "orderCount" };
var sortColumn = sortField == null ? "u.id" : sortColumns[sortField];
assert sortColumn != null : 0, '不支持的排序字段';

// 方向单独白名单，非法值明确报错，不做字符串替换
var direction = sortOrder == null ? "desc" : sortOrder;
assert direction == 'asc' or direction == 'desc' : 0, 'sortOrder 只能是 asc 或 desc';

var orderBy = sortColumn + ' ' + direction;

var sql = """
select u.id, u.name, u.created_at,
       count(o.id) as orderCount,
       coalesce(sum(o.amount), 0) as totalAmount
from sys_user u
left join biz_order o on o.user_id = u.id
<where>
  <if test="keyword != null and keyword != ''">
    and (u.name like concat('%', #{keyword}, '%') or u.phone like concat('%', #{keyword}, '%'))
  </if>
  <if test="userIds != null and !userIds.isEmpty()">
    and u.id in (#{userIds})
  </if>
  <if test="userIds != null and userIds.isEmpty()">
    and 1 = 2
  </if>
</where>
group by u.id, u.name, u.created_at
order by ${orderBy}
""";

return db.page(sql);
```

要点：

- 三引号 `"""` 才能写多行 SQL；普通引号里换行会打断语句。
- 一旦 SQL 里出现 `</where>`、`</if>`、`</foreach>`、`</trim>`、`</set>` 任一个，`BoundSql` 就走 XML 解析——整段必须是合法 XML，标签必须闭合。
- `<choose>`/`<when>`/`<otherwise>` 不存在。用 `<if>`/`<elseif>`/`<else>` 或脚本里的 `if` 分支。
- `#{userIds}` 传集合时自动展开成 N 个 `?`，比 `<foreach>` 少一层拼接。空集合会展开成 `()`，所以必须外面包 `<if>` 判**非空**（不只是判 null），并用一条互斥的 `1 = 2` 让空数组返回 0 行而不是全表。
- 需要循环下标、自定义分隔符或非 `in` 的拼接形态时才用 `<foreach>`；它同样在空集合时输出 `()`。
- `<where>` 会剥掉首个多余的 `and`/`or`，内容为空时整段消失。
- 实测上面这段的三条路径（用 `MybatisParser` 直接跑）：

  | `userIds` | 生成 SQL | 参数 |
  |---|---|---|
  | 未传 / `null` | 无过滤条件（全量，符合"可选筛选"语义） | `[]` |
  | `[]` | `... WHERE 1 = 2 ...` → 0 行 | `[]` |
  | `[1,2]` | `... WHERE u.id in (?,?) ...` | `[1, 2]` |

- 排序方向、表名、列名只能用 `${}`，且值必须是代码里的固定片段。列名和方向**分开**走白名单再拼接，比「拼好再正则替换方向」少一类失效路径。

---

## 4. 出站 HTTP 调用

假设：需要把请求转发到一个内部服务，`token` 来自 `env`。

```javascript
import http;
import env;

var token = env.get('internal.api.token');
assert token != null : 5001, '内部服务未配置';

var resp = http.connect(env.get('internal.api.base') + '/orders')
    .header('Authorization', 'Bearer ' + token)
    .header('Content-Type', 'application/json')
    .body({ orderId: orderId, qty: qty })
    .expectString()
    .post();

assert resp.getStatusCode().value() == 200 : 5002, '内部服务返回异常: ' + resp.getStatusCode().value();

// expectString 时 body 是字符串；需要对象就再解析
var result = resp.getBody()::json;
return { ok: true, remoteId: result.id };
```

要点：

- `http` 返回 Spring `ResponseEntity`，不是浏览器的 `Response`。取状态码是 `getStatusCode().value()`。
- 默认方法 GET；`post()` 只是 `method(POST).execute()` 的简写。
- 想拿字节用 `expectBytes()`，想拿字符串用 `expectString()`；默认转换器对中文不友好时显式 `expectString()`。
- 目标 URL 必须来自可信配置或 allowlist，不能是用户直接传入的值（SSRF）。
- `::json` 是 magic-api 注册的 `ClassConverter`（`MagicJsonAutoConfiguration`），把字符串转成 Map/List。解析失败会抛异常，属于"真异常"，让它抛出去。
- 没有 `fetch`、没有 Promise。并发用 `async` + `.get()`。

---

## 5. 自定义响应（少用）

只有在契约明确要求非标准响应形态时才用：

```javascript
import response;

// 下载：绕过统一结果包装
return response.download(bytes, '订单.xlsx');
```

```javascript
import response;

// 只加响应头，仍然返回普通业务值
response.setHeader('X-Trace-Id', traceId);
return { id: id };
```

---

## 6. 跨脚本调用（函数脚本）

函数脚本放在 `/order` 分组下、`path` 为 `check`，`parameters` 依次声明 `orderId`、`userId`：

```javascript
import '@/order/check' as checkOrder;

// 只接受位置参数，按 parameters 的声明顺序绑定
var ok = checkOrder(id, currentUserId);
assert ok : 4004, '订单状态不允许该操作';
```

- **路径 = 分组 path 链 + 函数脚本 path**，前缀 `@/`。分组 `/order` 下 `check` 就是 `@/order/check`。
- **只接受位置参数**。实测 `checkOrder({orderId: id})`、`checkOrder([id])`、`checkOrder()` 全部 `code:-1`——传 Map 或 List 不会自动拆包。
- 函数脚本的上下文是「调用方的根变量 + 按定义顺序绑定的实参」。
- 函数内的 `exit` 会转成 `MagicExitException` 抛给调用方，终止整个请求——不是"函数返回一个错误值"。要让调用方自行判断，函数里 `return false`。
