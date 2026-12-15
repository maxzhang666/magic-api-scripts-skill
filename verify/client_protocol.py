#!/usr/bin/env python3
"""magic_api_client.py 的协议分发回归（不需要实例，毫秒级）。

只替换 HTTP 层，断言每个命令在 1.x、2.2.2、高于 2.2.2 的部署上发出的请求形状：
路径、Content-Type、body 是否加密、表单还是 JSON。

为什么要这个：高于 2.2.2 的版本没有公开 jar，起不了本地实例；而写请求形状又必须固定下来。

用法：python3 verify/client_protocol.py
"""
import base64
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

import magic_api_client as cli  # noqa: E402

# 本脚本只断言请求形状，全部打到假 HTTP 层，不碰任何实例；门禁由 guard_test.py 覆盖。
_n = cli.new_nonce()
cli.arm(_n)
cli.grant("destroy", _n)

PASS = 0
FAIL = 0
SENT = []


def check(claim, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print("PASS %s" % claim)
    else:
        FAIL += 1
        print("FAIL %s\n     want=%r\n     got =%r" % (claim, want, got))


def install(version, web="magic/web", prefix="/magic", respond=None):
    """把 HTTP 层换成记录器；config.json 直接返回给定版本。"""
    del SENT[:]
    cli.WEB = "http://h:1/" + web.strip("/")
    cli._CONFIG.clear()
    cli._CONFIG[cli.WEB] = {"version": version, "web": web, "prefix": prefix}

    def fake_request(path, data=None, ctype=None, method=None, raw=False):
        SENT.append({"path": path, "data": data, "ctype": ctype,
                     "method": method or ("POST" if data is not None else "GET")})
        body = respond(path, data) if respond else {"code": 1, "message": "ok", "data": "ID"}
        return 200, {}, json.dumps(body)

    cli._request = fake_request


def last():
    return SENT[-1]


def sent_json(entry):
    d = entry["data"]
    return d if isinstance(d, dict) else json.loads(d.decode() if isinstance(d, bytes) else d)


def using(*v):
    return "%s" % " / ".join(v)


# ---------- 已发布接口 URL ----------

for version, web, prefix, want in [
        ("3.0.1", "ctx/workbench", None, "http://h:1/a/b"),
        ("3.0.1", "magic/web", "/magic", "http://h:1/magic/a/b"),
        ("2.2.2", "magic/web", "/magic", "http://h:1/magic/a/b"),
        ("1.7.5", "workbench", "/", "http://h:1/a/b")]:
    cli.WEB = "http://h:1/" + web
    cli._CONFIG.clear()
    cli._CONFIG[cli.WEB] = {"version": version, "web": web, "prefix": prefix}
    check("%s 已发布 URL 拼接（web=%s prefix=%s）" % (version, web, prefix),
          cli.public_url("/a/b"), want)
cli.WEB = "http://h:1/ctx/workbench"
cli._CONFIG.clear()
cli._CONFIG[cli.WEB] = {"version": "3.0.1", "web": "ctx/workbench", "prefix": None}
check("高版本部署：web 不带前导 / 也不产生双斜杠",
      cli.public_url("/x"), "http://h:1/x")

# ---------- 高于 2.2.2：写文件是明文 JSON ----------

install("3.0.1")
cli.save_api("g1", "hello", "hello", "return 1;")
e = last()
check("高版本 保存接口走 /resource/file/api/save?auto=0", e["path"], "/resource/file/api/save?auto=0")
check("高版本 保存接口是 JSON", e["ctype"], "application/json")
check("高版本 保存接口 body 不加密", sent_json(e)["script"], "return 1;")
check("高版本 保存接口带分组 id", sent_json(e)["groupId"], "g1")

install("3.0.1")
cli.save_function("g2", "fn", "fn", "return 2;")
e = last()
check("高版本 保存函数走 /resource/file/function/save?auto=0",
      e["path"], "/resource/file/function/save?auto=0")
check("高版本 保存函数是 JSON", e["ctype"], "application/json")

# ---------- 高于 2.2.2：动作类接口仍用表单参数 ----------
# 前端发 JSON body，但服务端按 request param 绑定：发 JSON 时参数为 null，
# 实测 delete/move 会回 1007「找不到对应文件或分组」。所以这里锁住「必须发表单」。

install("3.0.1")
cli.delete("id1")
e = last()
check("高版本 删除走 /resource/delete", e["path"], "/resource/delete")
check("高版本 删除用表单参数", urllib.parse.parse_qs(e["data"]), {"id": ["id1"]})
check("高版本 删除是表单 Content-Type", e["ctype"], "application/x-www-form-urlencoded")

install("3.0.1")
cli.move("id1", "g9")
check("高版本 迁移参数", urllib.parse.parse_qs(last()["data"]), {"src": ["id1"], "groupId": ["g9"]})

install("3.0.1", respond=lambda p, d: {"code": 1, "message": "ok", "data": True})
cli.lock("id1")
check("高版本 锁定路径", last()["path"], "/resource/lock")
check("高版本 锁定参数", urllib.parse.parse_qs(last()["data"]), {"id": ["id1"]})
cli.lock("id1", unlock=True)
check("高版本 解锁路径", last()["path"], "/resource/unlock")
check("高版本 解锁也是表单", last()["ctype"], "application/x-www-form-urlencoded")

install("3.0.1")
cli.search("abc")
check("高版本 搜索参数", urllib.parse.parse_qs(last()["data"]), {"keyword": ["abc"]})

# ---------- 高于 2.2.2：分组保存 ----------

install("3.0.1")
cli.save_group("api", "demo", "/demo", parent_id="0")
check("高版本 新建分组走 folder/save", last()["path"], "/resource/folder/save")
check("高版本 新建分组 body", sent_json(last()),
      {"name": "demo", "type": "api", "parentId": "0", "path": "/demo"})

tree = {"api": {"node": {"id": "0"}, "children": [
    {"node": {"id": "g1", "name": "demo", "type": "api", "parentId": "0", "path": "/demo",
              "paths": [], "options": []}, "children": [
        {"node": {"id": "f1", "name": "hello", "type": "api", "groupId": "g1"},
         "children": []}]}]}}


def retree(path, data):
    if path == "/resource":
        return {"code": 1, "message": "ok", "data": tree}
    return {"code": 1, "message": "ok", "data": "g1"}


install("3.0.1", respond=retree)
cli.save_group("api", "demo2", gid="g1")
body = sent_json(last())
check("高版本 更新分组仍走 folder/save", last()["path"], "/resource/folder/save")
check("高版本 更新分组保留 paths/options", (body["paths"], body["options"]), ([], []))
check("高版本 更新分组带回 type", body["type"], "api")
check("高版本 更新分组没传父分组就不动它", body["parentId"], "0")
check("高版本 更新分组去掉了树字段",
      [k for k in ("children", "opened", "folder") if k in body], [])

install("3.0.1", respond=retree)
check("高版本 按全路径找分组", cli.find("/demo"), "g1")
check("高版本 树里能看到接口", [n["id"] for _, n in cli.flatten(cli.tree("api"))], ["0", "g1", "f1"])

# ---------- 2.x：不变 ----------

install("2.2.2")
cli.save_api("g1", "hello", "hello", "return 1;")
e = last()
check("2.x 保存接口路径", e["path"], "/resource/file/api/save")
check("2.x 保存接口是 octet-stream", e["ctype"], "application/octet-stream")
raw = e["data"]
plain = base64.b64decode(cli.rot13(raw)).decode()
check("2.x 保存接口 body 是 ROT13(Base64(JSON))", json.loads(plain)["script"], "return 1;")

install("2.2.2")
cli.delete("id1")
check("2.x 删除仍用表单", urllib.parse.parse_qs(last()["data"]), {"id": ["id1"]})
check("2.x 删除 Content-Type", last()["ctype"], "application/x-www-form-urlencoded")

# 分界点：2.2.2 仍用加密保存；高于它就按「更高版本」走明文（差异只在更高版本上出现过）
install("2.2.3")
cli.save_api("g1", "hello", "hello", "return 1;")
check("2.2.3 已跨过分界点，保存改走明文 JSON", last()["ctype"], "application/json")
check("2.2.3 保存路径带 auto", last()["path"], "/resource/file/api/save?auto=0")

# ---------- 1.x：不变 ----------

def v1_lists(path, data):
    """1.x 的 tree() 靠列表接口自己拼，先给出空树。"""
    if path.startswith("/group/list") or path in ("/list", "/function/list", "/datasource/list"):
        return {"code": 1, "message": "ok", "data": [{"id": "g1", "name": "demo", "type": "1",
                                                      "parentId": "0", "path": "demo"}]}
    return {"code": 1, "message": "ok", "data": "ID"}


install("1.7.5", web="workbench", respond=v1_lists)
cli.save_api("g1", "hello", "hello", "return 1;")
e = last()
check("1.x 保存接口路径", e["path"], "/save")
check("1.x 接口选项是 JSON 字符串", sent_json(e)["option"], '[{"name": "require_login", "value": "false"}]')
check("1.x body 是明文 JSON", e["ctype"], "application/json")

print("\n==== PASS %d  FAIL %d ====" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
