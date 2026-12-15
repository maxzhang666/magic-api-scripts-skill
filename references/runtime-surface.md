# 运行时真实提供什么：`/classes`

skill 里的模块清单来自 `magic-api 2.2.2` + Spring Boot 默认装配。**目标部署可能装了插件、写了自定义模块**,也可能少装依赖。写脚本前先问部署自己有什么,别按文档假设。

## 只读枚举（不需要登录令牌也能试,建议带）

```bash
curl -s http://host/magic/web/classes        # 2.x / 3.x；1.x 是 /classes
```

返回三类:

| 键 | 内容 |
|---|---|
| `classes` | 自动导入的模块与常用类，键就是脚本里的变量名（`db`、`request`、`cache`…），每项带 `className` 与 `methods`（含参数类型、返回类型、注释） |
| `functions` | 内置函数（`range`、`now`、`ifnull`、`sum`、`group_concat`…） |
| `extensions` | 扩展方法挂在哪个类型上（`java.lang.Object` 上有 `asString`/`asInt`/`asDate`，`java.util.Collection` 上有 `size`/`join`/`sum`…） |

`methods` 里的参数和返回类型是真签名,比文档可靠。用 `guard` 看更快:

```bash
python3 scripts/magic_api_guard.py classes            # 列出所有模块与函数数
python3 scripts/magic_api_guard.py classes file       # 打印某个模块的方法签名
```

## 自定义模块长什么样（示意的形状，不是某个部署的清单）

插件或二开会往 `classes` 里加模块。典型的三类:

| 形状 | 例子 | 用法 |
|---|---|---|
| 直接给方法 | `file.downCNS3File(bucket, path, rename)` | 按 `/classes` 返回的真签名调用 |
| 先取客户端再调 | `oss.getOssClient()`、`amazon.getSpApi()` | 拿到对象后继续点，方法名同样以 `/classes` 为准 |
| 只有一个统一入口 | `redis.execute(methodName, parameters)` | 方法名是字符串，参数是 List，写错只有运行时才知道 |

`saveFormat`、枚举常量这类参数值不要凭猜：先查模块源码或问维护者，别把猜测写进生产脚本。

## 用法规则

1. **换部署先跑 `/classes`**，把实际模块列出来，再决定脚本能不能引用某个模块。
2. 文档里写了、`/classes` 里没有的模块 → 不能假设能用；写进交付说明的「部署前提」。
3. `/classes` 里有的模块 → 用它的真签名，别按名字猜参数顺序。
4. 自定义模块的行为（尤其 `file` 的 S3 与 Excel）没有在本文验证过，只验证了签名可枚举。真用之前调一次最小请求。
5. 1.x 也支持 `/classes`；模块集合通常更小，别把 2.x/3.x 的清单当 1.x 的。
