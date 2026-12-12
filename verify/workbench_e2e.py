#!/usr/bin/env python3
"""工作台 API（references/workbench-api.md）的端到端回归。

启动一个真实 magic-api 实例，用 HTTP 走完：建分组 → 建接口 → 调用 → 改 → 调用 → 锁定/解锁
→ 迁移 → 建函数脚本 → 跨脚本调用 → 搜索 → 删除 → 404。

前置：java、maven、可联网拉 maven 依赖（首次）。
用法：python3 verify/workbench_e2e.py
"""
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

API_VERSION = os.environ.get("MAGIC_API_VERSION", "2.2.2")
BOOT_VERSION = os.environ.get("SPRING_BOOT_VERSION", "2.7.18")

PASS = 0
FAIL = 0


def check(claim, got, want):
    global PASS, FAIL
    ok = got == want
    if ok:
        PASS += 1
        print(f"PASS {claim}")
    else:
        FAIL += 1
        print(f"FAIL {claim}\n     want={want!r}\n     got ={got!r}")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def rot13(s):
    return "".join(
        chr((ord(c) - 97 + 13) % 26 + 97) if "a" <= c <= "z"
        else chr((ord(c) - 65 + 13) % 26 + 65) if "A" <= c <= "Z"
        else c
        for c in s)


def enc(obj):
    return rot13(base64.b64encode(json.dumps(obj, ensure_ascii=False).encode()).decode())


def build_project(root):
    os.makedirs(os.path.join(root, "src/main/java/w"), exist_ok=True)
    os.makedirs(os.path.join(root, "src/main/resources"), exist_ok=True)
    with open(os.path.join(root, "pom.xml"), "w") as f:
        f.write(f"""<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>w</groupId><artifactId>wb</artifactId><version>1</version>
  <parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId><version>{BOOT_VERSION}</version></parent>
  <properties><java.version>11</java.version></properties>
  <dependencies>
    <dependency><groupId>org.ssssssss</groupId><artifactId>magic-api-spring-boot-starter</artifactId><version>{API_VERSION}</version></dependency>
    <dependency><groupId>com.h2database</groupId><artifactId>h2</artifactId></dependency>
    <dependency><groupId>com.zaxxer</groupId><artifactId>HikariCP</artifactId></dependency>
  </dependencies>
</project>
""")
    with open(os.path.join(root, "src/main/java/w/App.java"), "w") as f:
        f.write("""package w;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;

@SpringBootApplication
public class App {
    public static void main(String[] args) { SpringApplication.run(App.class, args); }

    @Bean
    public javax.sql.DataSource dataSource() {
        org.springframework.jdbc.datasource.DriverManagerDataSource d =
            new org.springframework.jdbc.datasource.DriverManagerDataSource(
                "jdbc:h2:mem:demo;DB_CLOSE_DELAY=-1", "sa", "");
        d.setDriverClassName("org.h2.Driver");
        return d;
    }
}
""")
    with open(os.path.join(root, "src/main/resources/schema.sql"), "w") as f:
        f.write("drop table if exists users;\n"
                "create table users(id int primary key, name varchar(50), price decimal(10,2));\n"
                "insert into users values (1,'wendy',10.50),(2,'wang',20.25);\n")


def main():
    work = tempfile.mkdtemp(prefix="magicwb-")
    project = os.path.join(work, "proj")
    data = os.path.join(work, "data")
    build_project(project)

    port = free_port()
    with open(os.path.join(project, "src/main/resources/application.properties"), "w") as f:
        f.write(f"""server.port={port}
spring.sql.init.mode=always
magic-api.web=/magic/web
magic-api.resource.location={data}
logging.level.root=warn
""")

    print(f"# 构建 {project} (magic-api {API_VERSION})")
    subprocess.run(["mvn", "-q", "-o", "dependency:build-classpath", "-Dmdep.outputFile=cp.txt"],
                   cwd=project, check=True)
    cp = open(os.path.join(project, "cp.txt")).read().strip()
    full_cp = os.path.join(project, "target/classes") + os.pathsep + cp
    subprocess.run(["mvn", "-q", "-o", "compile"], cwd=project, check=True)

    log = open(os.path.join(work, "app.log"), "w")
    proc = subprocess.Popen(["java", "-cp", full_cp, "w.App"], cwd=project,
                            stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    web = base + "/magic/web"

    def http(path, data=None, ctype=None, raw=False):
        url = path if path.startswith("http") else web + path
        body = data.encode() if isinstance(data, str) else data
        req = urllib.request.Request(url, data=body,
                                     method="POST" if body is not None else "GET")
        if ctype:
            req.add_header("Content-Type", ctype)
        try:
            with urllib.request.urlopen(req) as r:
                b = r.read()
                return r.status, (b if raw else b.decode())
        except urllib.error.HTTPError as e:
            b = e.read()
            return e.code, (b if raw else b.decode())

    def jpost(path, obj=None, form=None):
        if form is not None:
            st, t = http(path, urllib.parse.urlencode(form), "application/x-www-form-urlencoded")
        else:
            st, t = http(path, json.dumps(obj or {}), "application/json")
        return json.loads(t)

    def save(folder, entity):
        st, t = http(f"/resource/file/{folder}/save", enc(entity), "application/octet-stream")
        return json.loads(t)

    try:
        deadline = time.time() + 180
        while time.time() < deadline:
            try:
                st, _ = http("/config.json")
                if st == 200:
                    break
            except Exception:
                pass
            if proc.poll() is not None:
                raise RuntimeError("应用启动失败，见 " + log.name)
            time.sleep(1)
        else:
            raise RuntimeError("启动超时")

        # config.json
        cfg = json.loads(http("/config.json")[1])   # 这个接口不套 code/message/data
        check("config.json 暴露版本", cfg["version"], API_VERSION)
        check("autoImportModuleList 默认只有 db", cfg["autoImportModuleList"], ["db"])

        # 分组
        r = jpost("/resource/folder/save", {"name": "demo", "type": "api", "parentId": "0", "path": "demo"})
        check("建分组返回 id", r["code"], 1)
        gid = r["data"]

        # 建接口
        ent = {"id": None, "groupId": gid, "name": "hello", "path": "hello", "method": "GET",
               "script": "return 1;", "parameters": [],
               "options": [{"name": "require_login", "value": "false"}],
               "headers": [], "paths": [], "description": ""}
        r = save("api", ent)
        check("建接口返回 id", r["code"], 1)
        aid = r["data"]

        # URL = 分组 path + 文件 path
        check("调用新建接口", json.loads(http(base + "/demo/hello")[1])["data"], 1)

        # 读详情
        d = json.loads(http(f"/resource/file/{aid}")[1])["data"]
        check("读详情拿到 script", d["script"], "return 1;")

        # 更新
        ent2 = dict(ent, id=aid, script="return 2;")
        check("更新返回同一 id", save("api", ent2)["data"], aid)
        check("更新后立即生效", json.loads(http(base + "/demo/hello")[1])["data"], 2)

        # auto=1 内容未变 -> 直接返回 id
        cur = json.loads(http(f"/resource/file/{aid}")[1])["data"]
        st, t = http("/resource/file/api/save?auto=1", enc(cur), "application/octet-stream")
        check("auto=1 内容未变返回 id", json.loads(t)["data"], aid)

        # 表单编码会被吞掉 -> NPE
        st, t = http("/resource/file/api/save",
                     base64.b64encode(b"x").decode(),
                     "application/x-www-form-urlencoded")
        check("form 编码 body 被吞 -> code -1", json.loads(t)["code"], -1)

        # 路径冲突
        check("同组同 path 冲突返回 1009", save("api", dict(ent, id=None, name="other"))["code"], 1009)

        # 锁
        check("锁定", jpost("/resource/lock", form={"id": aid})["data"], True)
        check("锁定后写入被拒 1008",
              save("api", dict(ent, id=aid, script="return 3;"))["code"], 1008)
        check("锁定期间接口仍可调用", json.loads(http(base + "/demo/hello")[1])["data"], 2)
        check("解锁", jpost("/resource/unlock", form={"id": aid})["data"], True)

        # 迁移
        r = jpost("/resource/folder/save", {"name": "other", "type": "api", "parentId": "0", "path": "other"})
        gid2 = r["data"]
        check("迁移", jpost("/resource/move", form={"src": aid, "groupId": gid2})["data"], True)
        check("迁移后旧 URL 404", http(base + "/demo/hello")[0], 404)
        check("迁移后新 URL 生效", json.loads(http(base + "/other/hello")[1])["data"], 2)

        # 函数脚本 + 跨脚本调用
        r = jpost("/resource/folder/save", {"name": "fn", "type": "function", "parentId": "0", "path": "fn"})
        fgid = r["data"]
        fn = {"id": None, "groupId": fgid, "name": "double", "path": "double",
              "script": "return times * 2;",
              "parameters": [{"name": "times", "required": True}],
              "options": [], "headers": [], "paths": [], "description": ""}
        check("建函数脚本", save("function", fn)["code"], 1)

        caller = {"id": None, "groupId": gid2, "name": "useFn", "path": "useFn", "method": "GET",
                  "script": "import '@/fn/double' as d;\nreturn d(21);",
                  "parameters": [], "options": [{"name": "require_login", "value": "false"}],
                  "headers": [], "paths": [], "description": ""}
        save("api", caller)
        check("函数脚本按位置传参", json.loads(http(base + "/other/useFn")[1])["data"], 42)

        bad = dict(caller, id=None, name="useFnMap", path="useFnMap",
                   script="import '@/fn/double' as d;\nreturn d({times:5});")
        save("api", bad)
        check("函数脚本不收 map 参数", json.loads(http(base + "/other/useFnMap")[1])["code"], -1)

        # 类型不匹配
        check("api 存进 function 分组 -> ClassCast",
              "FunctionInfo" in save("api", dict(caller, id=None, groupId=fgid, name="bad", path="bad"))["message"],
              True)

        # 搜索
        hits = jpost("/search", form={"keyword": "double"})
        check("搜索命中脚本内容", any(h["id"] for h in hits["data"]), True)

        # 删除
        check("删除接口", jpost("/resource/delete", form={"id": aid})["data"], True)
        check("删除后 URL 404", http(base + "/other/hello")[0], 404)
        check("重复删除返回 1007", jpost("/resource/delete", form={"id": aid})["code"], 1007)

        # 多数据源：注册第二个数据源并通过 db.<key> 访问
        ds = {"id": None, "groupId": "datasource:0", "name": "second", "key": "second",
              "url": "jdbc:h2:mem:second;DB_CLOSE_DELAY=-1", "driverClassName": "org.h2.Driver",
              "username": "sa", "password": "", "maxRows": -1}
        check("建数据源", save("datasource", ds)["code"], 1)

        multi = {"id": None, "groupId": gid2, "name": "multi", "path": "multi", "method": "GET",
                 "script": ("db.second.update('create table if not exists t(id int primary key)');\n"
                            "db.second.update('delete from t');\n"
                            "db.second.insert('insert into t(id) values (1)', null);\n"
                            "return db.second.selectInt('select count(1) from t');"),
                 "parameters": [], "options": [{"name": "require_login", "value": "false"}],
                 "headers": [], "paths": [], "description": ""}
        save("api", multi)
        check("db.<key> 切到第二个数据源", json.loads(http(base + "/other/multi")[1])["data"], 1)

        # 备份未启用
        check("未启用备份返回 1034", jpost("/backup/full", form={})["code"], 1034)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        if FAIL == 0:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print(f"\n保留现场：{work}（日志 app.log）")

    print(f"\n==== PASS {PASS}  FAIL {FAIL} ====")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
