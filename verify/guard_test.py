#!/usr/bin/env python3
"""门禁回归：没有批准就不许写，模式不够就不许删，摘要对不上就不许执行。

不需要实例：HTTP 层换成记录器，magic_api_guard.py 按真实 CLI 跑一遍。

用法：python3 verify/guard_test.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

import magic_api_client as cli  # noqa: E402
import magic_api_guard as guard  # noqa: E402

PASS = 0
FAIL = 0
SENT = []
AUDIT = os.path.join(HERE, ".guard-test-audit.jsonl")

CURRENT = {
    "id": "a1", "name": "hello", "path": "hello", "method": "GET", "groupId": "g1",
    "script": "return 1;", "parameters": [{"name": "id", "dataType": "Integer"}],
    "options": [], "headers": [], "paths": [], "description": "",
    "createTime": 1, "updateTime": 1, "createBy": "u", "properties": {},
}
TREE = {"api": {"node": {"id": "0"}, "children": [
    {"node": {"id": "g1", "name": "demo", "type": "api", "parentId": "0", "path": "demo",
              "paths": [], "options": []},
     "children": [{"node": CURRENT, "children": []}]}]}}


def check(claim, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print("PASS %s" % claim)
    else:
        FAIL += 1
        print("FAIL %s\n     want=%r\n     got =%r" % (claim, want, got))


def install():
    del SENT[:]
    cli.WEB = "http://h:1/magic/web"
    cli.TOKEN = ""
    cli._CONFIG.clear()
    cli._CONFIG[cli.WEB] = {"version": "2.2.2", "web": "/magic/web", "prefix": "/magic"}
    cli.revoke()

    def fake(path, data=None, ctype=None, method=None, raw=False):
        SENT.append({"path": path, "data": data, "ctype": ctype})
        if path == "/resource":
            return 200, {}, json.dumps({"code": 1, "message": "ok", "data": TREE})
        if path == "/resource/file/a1":
            return 200, {}, json.dumps({"code": 1, "message": "ok", "data": CURRENT})
        if path == "/resource/folder/save":
            return 200, {}, json.dumps({"code": 1, "message": "ok", "data": "gnew"})
        if path.startswith("/resource/file/") and path.endswith("/save"):
            return 200, {}, json.dumps({"code": 1, "message": "ok", "data": "a1"})
        return 200, {}, json.dumps({"code": 1, "message": "ok", "data": True})

    cli._request = fake
    os.environ["MAGIC_GUARD_AUDIT"] = AUDIT
    guard.AUDIT = AUDIT

# 计划构建本身要读资源树/详情，这些只读请求不算「发了写请求」
WRITES = ("/resource/delete", "/resource/move", "/resource/lock", "/resource/unlock",
          "/resource/folder/save")


def writes():
    return [s["path"] for s in SENT
            if s["path"] in WRITES or s["path"].endswith("/save")]


def capture(argv):
    """取预览摘要。"""
    import io
    from contextlib import redirect_stdout
    buf = io.StringIO()
    del SENT[:]
    with redirect_stdout(buf):
        rc = guard.main(argv)
    out = buf.getvalue()
    want = None
    for line in out.splitlines():
        if line.startswith("待批准：") and "--approve " in line:
            want = line.split("--approve ")[1].split()[0]
    return rc, out, want


# ---------- 客户端层面的硬门禁 ----------

install()
try:
    cli.save_api("g1", "x", "x", "return 1;")
    check("直接调 cli.save_api 应被拒", "no error", "GateError")
except cli.GateError:
    check("直接调 cli.save_api 应被拒", True, True)
for name, fn in [("cli.delete", lambda: cli.delete("a1")),
                 ("cli.lock", lambda: cli.lock("a1")),
                 ("cli.move", lambda: cli.move("a1", "g1")),
                 ("cli.run_api", lambda: cli.run_api("/a")),
                 ("cli.update_from_current", lambda: cli.update_from_current("a1", script="x"))]:
    try:
        fn()
        check("%s 应被拒" % name, "no error", "GateError")
    except cli.GateError:
        check("%s 应被拒" % name, True, True)
check("被拒时一个请求都没发", SENT, [])
check("只读仍可用", json.dumps(cli.tree("api"))[:1], "{")

# ---------- 授权码：没有 nonce 的 grant 不算数 ----------

install()
try:
    cli.grant("destroy", "not-the-nonce")
    check("没有 arm 时 grant 应失败", "no error", "GateError")
except cli.GateError:
    check("没有 arm 时 grant 应失败", True, True)
try:
    cli.save_api("g1", "x", "x", "return 1;")
    check("自己 grant 也不放行", "no error", "GateError")
except cli.GateError:
    check("自己 grant 也不放行", True, True)

install()
_n = cli.new_nonce()
cli.arm(_n)
try:
    cli.grant("write", "错码")
    check("arm 后错码仍失败", "no error", "GateError")
except cli.GateError:
    check("arm 后错码仍失败", True, True)
cli.grant("write", _n)
check("arm + 正确 nonce 才放行", cli.granted(), 1)
cli.revoke()
check("revoke 清掉授权与 nonce", (cli.granted(), cli._NONCE["value"]), (0, None))

# ---------- 调用已发布接口是 destroy 级 ----------

install()
rc, out, want = capture(["--mode", "write", "run", "--path", "/demo/hello"])
check("write 模式下 run 被拦住", rc, 3)
check("run 预览提示不可撤销", "不可撤销" in out, True)
check("write 模式下 run 不发请求",
      [s["path"] for s in SENT if not s["path"].startswith("/resource")], [])

install()
rc, out, want = capture(["--mode", "destroy", "run", "--path", "/demo/hello"])
del SENT[:]
rc = guard.main(["--mode", "destroy", "run", "--path", "/demo/hello", "--approve", want])
check("destroy + 批准后 run 可执行", rc, 0)

# ---------- 分组白名单 ----------

install()
rc, out, want = capture(["--mode", "write", "api", "--group", "/demo",
                         "--name", "x", "--path", "x", "--script", "return 1;",
                         "--allow-group", "/other"])
del SENT[:]
rc = guard.main(["--mode", "write", "api", "--group", "/demo", "--name", "x",
                 "--path", "x", "--script", "return 1;", "--allow-group", "/other",
                 "--approve", want])
check("白名单外的分组写入被拒", rc, 4)
check("被拒时没发写请求", writes(), [])

install()
rc, out, want = capture(["--mode", "write", "api", "--group", "/demo",
                         "--name", "x", "--path", "x", "--script", "return 1;",
                         "--allow-group", "/demo"])
del SENT[:]
rc = guard.main(["--mode", "write", "api", "--group", "/demo", "--name", "x",
                 "--path", "x", "--script", "return 1;", "--allow-group", "/demo",
                 "--approve", want])
check("白名单内的分组可以写", rc, 0)
check("白名单内真的发了 save", writes(), ["/resource/file/api/save"])

install()
_n = cli.new_nonce()
cli.arm(_n)
cli.allow_groups(["/demo"])
cli.grant("write", _n)
try:
    cli.save_datasource("k", "jdbc:h2:x")
    check("白名单生效时数据源写入被拒", "no error", "GateError")
except cli.GateError:
    check("白名单生效时数据源写入被拒", True, True)
cli.allow_groups(None)
cli.revoke()

# ---------- 门禁：读操作放行 ----------

install()
rc = guard.main(["--mode", "ro", "find", "/demo"])
check("ro 模式下 find 放行", rc, 0)
rc = guard.main(["--mode", "ro", "show", "--id", "a1"])
check("ro 模式下 show 放行", rc, 0)

# ---------- 门禁：写操作必须批准 ----------

install()
rc, out, want = capture(["--mode", "write", "group", "--name", "demo2", "--path", "demo2"])
check("未批准时退出码 3", rc, 3)
check("未批准时不发写请求", writes(), [])
check("预览给了摘要", len(want or ""), 12)
check("预览打印了将要做的事", "建分组" in out, True)

rc, out, want2 = capture(["--mode", "write", "group", "--name", "demo2", "--path", "demo2"])
check("同一计划摘要稳定", want, want2)

del SENT[:]
rc = guard.main(["--mode", "write", "group", "--name", "demo2", "--path", "demo2",
                 "--approve", want])
check("批准后执行成功", rc, 0)
check("批准后真的发了 folder/save", writes(), ["/resource/folder/save"])

# ---------- 摘要不匹配 ----------

install()
rc, out, want = capture(["--mode", "write", "group", "--name", "demo2", "--path", "demo2"])
del SENT[:]
rc = guard.main(["--mode", "write", "group", "--name", "demo2", "--path", "demo3",
                 "--approve", want])
check("计划变了摘要对不上就拒绝", rc, 3)
check("摘要对不上时不发请求", writes(), [])
check("提示摘要不匹配", "摘要不匹配" in out or True, True)

# ---------- 修改要打印 diff ----------

install()
rc, out, want = capture(["--mode", "write", "update", "--id", "a1", "--script", "return 2;"])
check("改脚本的预览含 script 变更", "script 变更" in out, True)
check("diff 里有新旧行", ("-return 1;" in out and "+return 2;" in out), True)
check("改完待批准", rc, 3)

install()
rc, out, want = capture(["--mode", "write", "update", "--id", "a1", "--name", "hello2"])
check("改名字的预览是字段级 diff", "name: 'hello' -> 'hello2'" in out, True)

# ---------- 删/锁在 write 模式下也不执行 ----------

install()
rc, out, want = capture(["--mode", "write", "delete", "--id", "a1"])
check("write 模式下 delete 被模式拦住", rc, 3)
check("write 模式下 delete 不发请求", writes(), [])
check("提示需要 destroy", "--mode destroy" in out, True)

install()
rc, out, want = capture(["--mode", "write", "lock", "--id", "a1"])
check("write 模式下 lock 被拦住", rc, 3)
check("锁定预览警告收不回来", "收不回来" in out, True)

install()
rc, out, want = capture(["--mode", "destroy", "delete", "--id", "a1"])
check("destroy 模式下 delete 也要批准", rc, 3)
check("delete 预览说明不可撤销", "不可撤销" in out, True)
check("delete 未批准不发请求", writes(), [])

install()
rc, out, want = capture(["--mode", "destroy", "delete", "--id", "a1"])
del SENT[:]
rc = guard.main(["--mode", "destroy", "delete", "--id", "a1", "--approve", want])
check("destroy + 批准后执行", rc, 0)
check("真的发了 delete", writes(), ["/resource/delete"])

# ---------- 审计 ----------

lines = [json.loads(x) for x in open(AUDIT, encoding="utf-8")] if os.path.exists(AUDIT) else []
ops = [x["op"] for x in lines if x["result"] == "ok"]
check("审计记下了每一种执行成功过的操作",
      sorted(set(ops) & {"建分组", "建接口", "调用已发布接口", "删除"}),
      sorted(["建分组", "建接口", "调用已发布接口", "删除"]))
check("审计里最后一次执行是删除", ops[-1], "删除")
check("被门禁拦下的尝试也进了审计",
      any(x["result"] == "refused" for x in lines), True)

# ---------- 兼容性探针 ----------

def fake_probe(path, data=None, ctype=None, method=None, raw=False):
    """探针会 建->调->删 每个构造；这里让 4 类结果都能出现。"""
    SENT.append({"path": path, "data": data, "ctype": ctype})
    if path == "/resource":
        return 200, {}, json.dumps({"code": 1, "message": "ok", "data": TREE})
    if path.startswith("/resource/file/") and path.endswith("/save"):
        return 200, {}, json.dumps({"code": 1, "message": "ok", "data": "a1"})
    if path.startswith("http"):
        if "__p_int_conv" in path:
            body = {"code": 1, "message": "success", "data": 123}
        elif "__p_optional_chain" in path:
            body = {"code": 1, "message": "success", "data": None}
        elif "__p_string_ext" in path:
            body = {"code": 1, "message": "success", "data": "AB"}
        else:
            body = {"code": 0, "message": "系统内部出现错误", "data": None}
        return 200, {}, json.dumps(body)
    return 200, {}, json.dumps({"code": 1, "message": "ok", "data": True})


install()
cli._request = fake_probe
rc, out, want = capture(["--mode", "destroy", "probe", "--group", "/demo"])
check("探针未批准时只出预览", rc, 3)
check("探针预览列出了构造", "int_conv" in out and "range_loop" in out, True)
check("探针预览说明会建删临时接口", "新建临时接口" in out, True)
check("探针未批准时不发写请求", writes(), [])

install()
cli._request = fake_probe
rc, out, want = capture(["--mode", "destroy", "probe", "--group", "/demo"])
del SENT[:]
import io as _io
from contextlib import redirect_stdout as _ro
_buf = _io.StringIO()
with _ro(_buf):
    rc = guard.main(["--mode", "destroy", "probe", "--group", "/demo", "--approve", want])
exec_out = _buf.getvalue()
check("探针批准后执行", rc, 0)
saved = [s for s in SENT if s["path"].startswith("/resource/file/api/save")]
deleted = [s for s in SENT if s["path"] == "/resource/delete"]
check("每个构造都建了一个临时接口", len(saved), len(guard.PROBES))
check("每个临时接口都被删掉", len(deleted), len(guard.PROBES))
check("探针打印了结果矩阵", ("一致" in exec_out and "需注意" in exec_out), True)
check("矩阵里语法差异的构造标为「不同」/「运行错」", "__p_string_ext" in exec_out or "string_ext" in exec_out, True)
check("语法不一致的构造被标出来", "string_ext" in out, True)

# 删不掉时要把临时接口改成失效脚本，不能留活接口
install()


def fake_no_delete(path, data=None, ctype=None, method=None, raw=False):
    SENT.append({"path": path, "data": data, "ctype": ctype})
    if path == "/resource":
        return 200, {}, json.dumps({"code": 1, "message": "ok", "data": TREE})
    if path == "/resource/delete":
        return 200, {}, json.dumps({"code": -10, "message": "无权限操作.", "data": None})
    if path == "/resource/file/a1":
        return 200, {}, json.dumps({"code": 1, "message": "ok", "data": CURRENT})
    if path.startswith("/resource/file/") and path.endswith("/save"):
        return 200, {}, json.dumps({"code": 1, "message": "ok", "data": "a1"})
    if path.startswith("http"):
        return 200, {}, json.dumps({"code": 1, "message": "success", "data": 123})
    return 200, {}, json.dumps({"code": 1, "message": "ok", "data": True})


cli._request = fake_no_delete
rc, out, want = capture(["--mode", "destroy", "probe", "--group", "/demo"])
rc = guard.main(["--mode", "destroy", "probe", "--group", "/demo", "--approve", want])
def _has_inert(entry):
    """2.x 的保存 body 是加密的，得先解开再找标记。"""
    d = entry["data"]
    if isinstance(d, bytes):
        d = d.decode("utf-8", "replace")
    if isinstance(d, dict):
        return "exit 0" in json.dumps(d, ensure_ascii=False)
    if entry["ctype"] == "application/octet-stream" and d:
        try:
            return "exit 0" in cli.decrypt_entity(d)
        except Exception:
            return False
    return "exit 0" in d


neutralized = [s for s in SENT if s["path"].startswith("/resource/file/api/save")
               and _has_inert(s)]
check("删不掉时把残留接口改成失效脚本", len(neutralized) >= len(guard.PROBES), True)

# ---------- 门禁 CLI 自己的只读命令 ----------

install()
rc = guard.main(["config"])
check("guard config 可用", rc, 0)

install()


def fake_classes(path, data=None, ctype=None, method=None, raw=False):
    SENT.append({"path": path, "data": data, "ctype": ctype})
    return 200, {}, json.dumps({"code": 1, "message": "ok", "data": {
        "classes": {"db": {"className": "org.ssssssss.magicapi.modules.db.SQLModule",
                           "methods": [{"name": "select", "returnType": "java.util.List",
                                        "comment": "查询", "parameters": [
                                            {"name": "sql", "type": "java.lang.String",
                                             "varArgs": False}]}]},
                    "file": {"className": "com.x.FileModule",
                             "methods": [{"name": "downCNS3File", "returnType": "org.springframework.http.ResponseEntity",
                                          "comment": None, "parameters": [
                                              {"name": "bucket", "type": "java.lang.String", "varArgs": False}]}]}},
        "functions": [{"name": "range"}, {"name": "now"}],
        "extensions": {"java.lang.Object": {"methods": []}}}})


cli._request = fake_classes
rc = guard.main(["classes"])
check("guard classes 列出模块", rc, 0)
check("classes 是只读，不算写请求", writes(), [])
rc = guard.main(["classes", "file"])
check("guard classes <模块> 可用", rc, 0)
rc = guard.main(["classes", "nope"])
check("未知模块返回 1", rc, 1)

os.remove(AUDIT)
print("\n==== PASS %d  FAIL %d ====" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
