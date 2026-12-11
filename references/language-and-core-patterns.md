# MagicScript 语法与核心模式

## 运行时与语法边界

本仓库通过 `MagicScript.create(...).execute(context)` 执行脚本文本，并在 `pom.xml` 将 `magic-script` 固定为 `1.9.0`。MagicScript 看起来可能类似 JavaScript，但语法、类型转换、标准函数、Java 互操作和扩展都由 MagicScript 版本与运行时注册项决定。Node.js、浏览器或通用 JavaScript parser 不是本项目兼容性依据。

仓库代码示范了 `var`、`return` 和箭头函数回调，例如 `() => { ... }`。这只确认这些语法形式出现在项目用法中，不代表标准 ECMAScript 的全部特性可用。

## 生成脚本时的规则

- 优先选用仓库现有脚本或编辑器补全确认过的窄语法；遇到陌生语法，先查版本匹配的 MagicScript 文档或在目标编辑器/运行时验证。
- 不要默认使用 `import`、`require`、`process`、`window`、`document`、`fetch`、Promise、`async`/`await`、解构、可选链或任意 Java 类访问。只有目标运行时明确提供时才可使用。
- 不要假定对象具有普通 JavaScript 数组、字符串或集合方法。确认脚本中的值类型及其扩展方法。
- 对正确性有影响的空值、类型转换、布尔判断和异常行为要显式处理，避免依赖未验证的隐式转换。
- API 脚本结果会继续交给 magic-api 的结果处理器。函数、表达式、任务或插件回调可能遵循不同调用契约，不要直接照搬 API 脚本的变量和返回行为。

## 已有源码用法

`RequestHandler` 将声明的 API 参数按名称放入脚本上下文；`SQLModule.selectOne` 会返回单行或 `null`：

```javascript
return db.selectOne("select id, name from users where id = #{id}");
```

仓库用箭头函数传给 `db.transaction`。回调正常完成时提交；抛出异常时回滚并重新抛出：

```javascript
return db.transaction(() => {
    db.update("update accounts set status = #{status} where id = #{id}");
    return db.selectOne("select id, status from accounts where id = #{id}");
});
```

这些示例仅用于确认代码库实际使用的模式，不能推断其他 JS 语法或 API 也受支持。

## 不确定语法的决策流程

1. 查本项目声明的 MagicScript 版本与现有代码中的相同语法。
2. 查目标编辑器补全、悬浮提示或版本对应的文档。
3. 在相同 magic-api 版本与配置下运行最小调试请求。
4. 若仍无法验证，选择已知可用的简单写法，或明确标注兼容性假设；不要默默把平台语法改成看似等价的 JavaScript。
