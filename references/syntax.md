# MagicScript 语法

执行器是 `magic-script` 1.9.0（本仓库 `pom.xml` 的 `magic-script.version`），magic-api 2.2.2。

本文件两条依据来源，冲突时以实测为准：

- **实测**：用 `magic-api-2.2.2.jar` + `magic-script-1.9.0.jar` 直接跑 `MagicScript.create(src).execute(ctx)` 与 `TextSqlNode.parseSql`，输出见各条目。
- **源码**：类名+行为可复核。

## 与 JavaScript 的差异

| 项 | 行为 | 依据 |
|---|---|---|
| `var` / `let` / `const` | 都是变量声明，`const` 不可重赋值 | 实测 `let a=1; const b=2;` → 3 |
| `and` / `or` | 关键字，等价 `&&` / `||`，短路 | 实测 `true and false \|\| true` → `true` |
| `==` | 值比较；任一操作数是数字时按 `BigDecimal` 比；`List`/`Map` 走 `Objects.equals` | 实测 `1 == 1.0` → true，`'1' == 1` → true，`[1,2] == [1,2]` → true |
| `===` | 严格 `Objects.equals`，不做数值归一 | 实测 `1 === 1.0` → **false** |
| `+=` `-=` `++` `--` | 支持 | 实测 `var i=0; i+=5; i++;` → 6 |
| `console` / `require` / `fetch` / `Promise` | 不存在 | 没有对应注册 |
| 匿名函数 `function(x){}` | **不支持** | 实测报错 `期待 ',', 获得 '{'`。只能用 `x => ...` 或 `(a,b) => ...` |
| C 风格 `for(;;)` | **不支持** | 实测 `for(;i<2;i++)` 报 `期待 'an identifier'`。只有 `for-in` / `while` |
| 逗号表达式 `(1,2)` | 不支持 | 实测报错 |
| `str.length` 属性 | **不支持**，必须 `str.length()` | 实测 `'abc'.length` → `找不到属性length`；`'abc'.length()` → 3 |
| 数组 `arr.length` 属性 | 支持 | Java 数组语义 |
| 字符串模板 `` `${}` `` | 不存在 | 用 `+` 拼接；`'a' + 1` → `"a1"` |
| 整数除法 | 整除 | 实测 `7 / 2` → `3`；`7.0 / 2` → `3.5` |
| 真值判断 | `if(0)` 假、`if('')` 假、`if('x')` 真 | `BooleanLiteral.isTrue`；**官方文档把“非空字符串”列进假值列表是笔误** |

## 字面量

| 类型 | 写法 | 实测 |
|---|---|---|
| int | `123` | — |
| long / float / double | `123L` / `123F` / `123D` | — |
| **BigDecimal** | `9.9M` | `9.9M * 3` → `BigDecimal 29.7` |
| byte / short | `123B` / `123S` | — |
| string | `'a'`、`"a"`、`"""多行"""` | `"""` 保留首尾换行，通常要 `.trim()` |
| regex | `/\d+/g` | `'a1b2'.replace(/[0-9]/g,'#')` → `a#b#` |
| list / map | `[1,2]` / `{k: v}` | 下标和点访问都可用：`m.a`、`m['a']` |

`0.1 + 0.2` → `0.30000000000000004`（double）。金额一律 `M` 字面量或 `.asDecimal()`。

## 类型转换 `::`

**只有这些目标类型可用**（`ClassConverter` 静态注册）：`int`、`double`、`long`、`byte`、`short`、`float`、`string`、`date`。另有各模块运行时注册的 `sql`、`json`、`stringify`。

```javascript
var a = "123"::int;                 // 123
var b = "abc"::int;                 // null —— 转换失败不抛异常，返回 null
var c = "abc"::int(111);            // 111 —— 传了默认值才用它
var d = "2020-01-01"::date('yyyy-MM-dd');   // ::date 必须带格式
```

实测要点：

- **`::decimal` 不存在**，`'9.9'::decimal` 返回 `null`（未注册的转换器返回 null）。要 BigDecimal 用 **`.asDecimal()`**。
- 转换失败返回默认值，没给默认值返回 `null`。所以 `amount::double * 2` 在 `amount` 非数字时会 NPE 风格的"运算不支持 (Integer,null)"，而不是给出可读错误。**需要报错就用 `assert` 先校验**。
- `::string` 走 `toString`。

## 推荐：用扩展方法而不是 `::`

| 目的 | 写法 | 实测 |
|---|---|---|
| 转 BigDecimal | `v.asDecimal()` | `'9.9'.asDecimal()` → `BigDecimal 9.9` |
| 转整数 | `v.asInt()` / `v.asInt(默认值)` | `'9.9'.asInt()` → `9`；`''.asInt(9)` → `9` |
| 转浮点 / 长整 / 字符串 / 日期 | `asDouble` `asLong` `asString` `asDate([fmt])` | `'2020-01-01'.asDate('yyyy-MM-dd')` → Date |
| 判类型 | `is` / `isString` / `isInt` / `isList` / `isMap` / `isDate` / `isDecimal` … | — |

`asDecimal()` 与 `::` 的失败行为相反，容易踩：

| 写法 | 实测 |
|---|---|
| `'abc'::int` | `null`（静默） |
| `'abc'.asDecimal()` | **抛 `NumberFormatException`** |
| `'abc'.asDecimal(0M)` | 返回默认值 `0M` |
| `''.asDecimal()` | **抛 `ArrayIndexOutOfBoundsException`**（空串走了另一条路径） |
| `null.asInt()` | **抛 `NullPointerException: 对象为空`** |

所以对用户输入做数值转换时，先判空再转换，或直接传默认值：`taxRate.asDecimal(0M)`。静默兜底可能掩盖脏数据，按业务契约决定要不要让异常抛出去。

## 控制流

```javascript
for (index, item in list) { ... }     // 需要下标才写 index
for (item in list) { ... }
for (key, value in map) { ... }
for (i in range(0, 99)) { ... }       // 闭区间；range(0,100) 求和 = 5050

var n = 10;
while (n) { n = n - 1; }               // 0 为假
```

`for` 只有这两种形式，没有 C 风格三段式。

## 提前返回与断言（实测语义）

```javascript
exit 401, 'nope', {a: 1};                  // → ExitValue[401, nope, {a=1}]
assert 1 == 2 : 400, 'boom', {a: 1};       // → ExitValue[400, boom, {a=1}]
```

- `assert 条件 : code[, message[, data]]` 编译成「条件为假则 `exit`」。两者的运行时结果完全一致，都是 `ExitValue`。
- `RequestHandler` 把 `ExitValue` 的前三个值当 `code` / `message` / `data`。
- **`exit` / `assert` 不能被脚本自己的 `try/catch` 吞掉**：实测 `try { exit 401,'nope'; } catch(e) { return 'caught'; }` 结果仍是 `ExitValue`。`TryStatement` 对 `MagicExitException` 单独重抛。
- `throw 'x'` 被 `catch(e)` 捕获后 `e` 是异常对象，`'caught:' + e` 得到 `caught:org.ssssssss.script.exception.MagicScriptRuntimeException: x`。

## import

```javascript
import log;                        // 模块
import log as logger;               // 模块改名
import 'java.util.UUID' as UUID;    // 带引号的类名
import java.util.UUID;              // 不带引号也行，实测可用
import 'java.util.*';               // 通配包
import '@/function/order/check' as checkOrder;   // 函数脚本
```

实测：`import 'java.text.SimpleDateFormat' as SDF; new SDF('yyyy').format(new Date())` → `"2026"`；`import 'java.util.*'; new Date()` 可用。

按类名导入时先按 Spring bean 取，取不到再 `Class.forName`。所以导入一个 bean 名会拿到 bean 实例。

## 集合与字符串方法（实测矩阵）

`List`（`StreamExtension`，注册在 `Collection`/`Object[]`/`Iterator`/`Enumeration` 上）：

| 方法 | 实测结果 |
|---|---|
| `map(x => ...)` / `filter(x => ...)` | 返回 `ArrayList` |
| `find(x => ...)` | 首个命中元素，无命中返回 `null` |
| `findIndex(x => ...)` | 下标（实测 `[1,2,3].findIndex(x=>x==2)` → `1`） |
| `findNotNull()` | 首个非空元素 |
| `each(x => ...)` | 返回原集合（`[1,2,3].each(x=>x*2)` → `[1,2,3]`） |
| `sort((a,b) => a-b)` | **必须传比较器**，`sort()` 无参报 `NoSuchMethodException` |
| `reserve()` | 反转（库里拼写就是 `reserve`，**`reverse()` 不存在**） |
| `shuffle()` | 乱序 |
| `distinct()` / `distinct(fn)` | 去重 |
| `limit(n)` / `skip(n)` | 截取 |
| `join(sep)` | 拼字符串；**没有 `join(sep, fn)` 重载** |
| `join(右集合, (l,r)=>..., [映射])` | 类 SQL join |
| `concat([...])` | 返回 `Object[]` |
| `toMap(k => v)` | `LinkedHashMap` |
| `group(x => key)` | `LinkedHashMap<key, List>` |
| `reduce((a,b) => ...)` | 归约，**保留元素类型**（BigDecimal 相加仍是 BigDecimal）；没有带初始值的重载 |
| `max()` / `min()` | 保留元素类型（BigDecimal 列表返回 BigDecimal） |
| `every` / `some` | 布尔 |
| `sum()` | **返回 `Double`**（`[1,2,3].sum()` → `6.0`，BigDecimal 列表也一样）。金额求和改用 `reduce((a,b)=>a+b)` |
| `avg()` / `first()` / `last()` / `size()` | 实测可用 |
| `push(x)` | 追加 |

`Map`：`size()` `isEmpty()` `get(k)` `put(k,v)` `keySet()` `sort()` `each()` `asBean(Class)` `asList((k,v,m)=>{...})` `merge` `replaceKey` `replaceAllKey` `asString`。实测 `m['missing']`、`m.missing` 都返回 `null` 不报错；`m.a.b` 在 `m.a` 非对象时抛「找不到属性b」；空 Map 字面量 `{}` 是合法的空 Map。

`String`：Java 原生方法全部可用（`isEmpty()` `length()` `substring` `split` `trim` `replace(char,char)` / `replace(Pattern,str)` `match(Pattern)`）。**`size()` 不存在**，字符串用 `length()`。

`Number`：`.round(scale)`（**必须带 scale**，`(1.5).round()` 报错）、`.ceil()`、`.floor()`、`.toFixed(n)`、`.asPercent(n)`。

`Date`：`.format('yyyy-MM-dd')`。

## 全局函数（`@Function` 注册，直接按名调用）

| 函数 | 实测 |
|---|---|
| `println(x)` / `print` / `printf` | 输出，返回 `null` |
| `uuid()` | 32 位无横线 |
| `is_null` / `not_null` / `ifnull(v, d)` | 判空/兜底 |
| `is_blank(s)` / `not_blank(s)` | **是全局函数，不是字符串方法**：`'abc'.is_blank()` 报 `NoSuchMethodException` |
| `range(from, to)` | 闭区间迭代器，可 `.join(',')` |
| `now()` / `current_timestamp()` / `current_timestamp_millis()` | 当前时间 |
| `date_format(d[, fmt])` | 格式化 |
| `round(n[, scale])` / `ceil` / `floor` / `percent(n[, scale])` | 数值 |
| `count/sum/avg/max/min(集合)` | 聚合，`sum` 返回 `Double` |
| `new_array(...)` / `new_int_array(n)` … | 建数组 |

## 可选链与展开

```javascript
var o = null;
o?.name            // null，不报错
o?.getName()       // null
[1, 2, ...rest]    // list 展开
{...map, k: 1}     // map 展开
sum(...[1,2,3])    // lambda 实参展开
```

## 异步

```javascript
var f = async db.select("select 1");
return f.get();

var tasks = [];
for (i in range(1, 10)) {
    tasks.add(async (i) => db.selectInt("select #{i}"));
}
return tasks.map(t => t.get());
```

`async` 只作用于方法调用/函数调用/lambda，返回 `Future`，没有 `await`。

## 变量同名声明会屏蔽自己（实测，静默出错）

```javascript
var page = page::int;      // page 变成 null —— 右侧引用的已经是新声明的 page
var p    = page::int;      // 正确：换个名字
return page::int;          // 正确：不声明，直接用
page = page::int;          // 正确：赋值而非声明
```

`var` / `let` 声明的变量在初始化表达式里就已经接管该名字，所以 `var x = x...` 拿到的 `x` 是未赋值的 `null`。**参数名不要用来做同名 `var` 声明**；要转换就换个名字或直接赋值。

## null 与越界（实测，容易静默出错）

| 写法 | 结果 |
|---|---|
| `'a' + null` / `1 + null` | `"anull"` / `"1null"` — **null 被拼成字面量 `null`**，不报错 |
| `list[5]`（越界） | `null`，不报错 |
| `list.get(5)`（越界） | **抛 `IndexOutOfBoundsException`** |
| `m.a.b`（`m.a` 是 1） | 抛 `找不到属性b` |
| `m['missing']` / `m.missing` | `null` |
| `nullVar.prop` | **抛 `NullPointerException: target is null`**；用 `nullVar?.prop` 才返回 `null` |
| `'x'.asInt()` | `0`（失败返回默认值 0） |
| `true ? null : 1` | `null` |

结论：`+` 拼字符串时先自己判 null，否则会得到 `"…null…"`；下标访问（`[]`）和 `get()` 越界行为不一致，取行数据要判空。

## 已知坑（都是实测踩出来的）

1. `var page = page::int;` → `page` 变 `null`。同名声明会屏蔽自己。
2. `sort()` 无参 → 报错，必须给比较器。
3. `reverse()` 不存在，是 `reserve()`。
4. `::decimal` 不存在，`::int` 失败返回 `null` 而非抛错。
5. `'abc'.is_blank()` → 报错，`is_blank('abc')` 才对。
6. `'abc'.length` → 报错，`length()`。
7. `sum()` 返回 `Double`，不是整数。
8. `function(){}` 匿名函数、`for(;;)`、逗号表达式都不支持。
9. `join(sep, fn)` 不存在；带映射的拼接自己 `map` 再 `join`。
10. `'a' + null` → `"anull"`，字符串拼接前先判 null。
