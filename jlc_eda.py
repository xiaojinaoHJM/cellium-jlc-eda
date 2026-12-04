# -*- coding: utf-8 -*-
"""嘉立创 EDA 专业版命令行客户端（lceda-pro CLI）封装

驱动本机运行中的嘉立创EDA专业版：查连接、开会话、执行扩展API脚本。
所有命令返回统一结构：{"success": bool, "ok": bool, "value": ..., "error": ..., "raw": ...}
"""

import json
import os
import shutil
import subprocess
from typing import Any, Dict, List, Optional

from app.core.interface.base_cell import BaseCell

_CANDIDATE_PATHS = [
    r"F:\LCEDA\lceda-pro.exe",
    r"C:\Program Files\lceda-pro\lceda-pro.exe",
    r"C:\Program Files (x86)\lceda-pro\lceda-pro.exe",
]


def _parse_json_output(text: str) -> Optional[dict]:
    """CLI 会夹带 chcp 报错噪音，从第一个 '{' 开始尝试解析"""
    if not text:
        return None
    for i, ch in enumerate(text):
        if ch == '{':
            try:
                return json.loads(text[i:])
            except Exception:
                continue
    return None


def _parse_protel2(txt: str) -> List[Dict[str, Any]]:
    """把 Protel2 网表解析成 [{name,count,pins}]，省掉每次手写 JS 解析"""
    nets: List[Dict[str, Any]] = []
    for blk in (txt or "").split("\n("):
        blk = blk.strip()
        if not blk:
            continue
        lines = [l for l in blk.splitlines() if l.strip()]
        if not lines:
            continue
        name = lines[0].lstrip("(").strip()
        if name.upper().startswith("PROTEL"):
            continue
        pins = []
        for l in lines[1:]:
            tok = l.strip().split()[0] if l.strip() else ""
            # 网表引脚形如 U1-13 / J1-A4B9 / R2-1
            if tok and "-" in tok and not tok.startswith("("):
                pins.append(tok)
        if pins:
            nets.append({"name": name, "count": len(pins), "pins": pins})
    return nets


def _norm_dir(p: str) -> str:
    """统一成正斜杠 + 结尾带斜杠，绕开 saveFileToFileSystem 的路径怪癖"""
    p = (p or "").replace("\\", "/").strip()
    if not p:
        return p
    # 只有盘符时补根目录，如 "C:" -> "C:/"
    if len(p) == 2 and p[1] == ":":
        return p + "/"
    return p if p.endswith("/") else p + "/"


class Lceda(BaseCell):
    """嘉立创EDA（立创EDA / LCEDA / EasyEDA / lceda-pro）专业版 CLI：用脚本驱动 PCB 设计"""

    @property
    def cell_name(self) -> str:
        # 对外标识用 JLC EDA（嘉立创EDA/立创EDA/LCEDA/lceda-pro 都是同一个东西）
        return "jlc_eda"

    # ---------- 基础设施 ----------

    def _cli(self) -> Optional[str]:
        p = shutil.which("lceda-pro")
        if p:
            return p
        for c in _CANDIDATE_PATHS:
            if os.path.exists(c):
                return c
        return None

    def _run(self, args: List[str], timeout: int = 180) -> Dict[str, Any]:
        exe = self._cli()
        if not exe:
            return {
                "success": False,
                "error": "找不到 lceda-pro.exe，请确认已安装嘉立创EDA专业版",
                "hint": "检查 F:\\LCEDA\\lceda-pro.exe 或把安装目录加入 PATH",
            }
        try:
            p = subprocess.run(
                [exe] + args,
                capture_output=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            return {"success": False, "error": f"命令超时（{timeout}s）", "cmd": args}
        except Exception as e:
            return {"success": False, "error": f"调用失败: {e}", "cmd": args}

        out = (p.stdout or "") + (p.stderr or "")
        data = _parse_json_output(out)
        if data is None:
            return {
                "success": p.returncode == 0,
                "error": None if p.returncode == 0 else out.strip()[:500],
                "raw": out.strip()[:2000],
                "cmd": args,
            }
        ok = bool(data.get("ok"))
        return {
            "success": ok,
            "ok": ok,
            "value": data.get("value"),
            "error": data.get("error"),
            "logs": data.get("logs"),
            "duration_ms": data.get("durationMs"),
            "cmd": args,
        }

    def _loads(self, s: str, default=None):
        s = (s or "").strip()
        if not s:
            return default
        if s[0] in "[{":
            try:
                return json.loads(s)
            except Exception:
                return default
        return default

    def _session(self, session: str = "") -> Optional[str]:
        """允许传 current 自动取第一个存活会话"""
        s = (session or "").strip()
        if s and s.lower() not in ("current", "auto", "default"):
            return s
        r = self._run(["session", "list"])
        items = r.get("value") or []
        for it in items:
            if it.get("status") == "alive":
                return it.get("sessionId")
        return None

    # ---------- 命令 ----------

    def _cmd_status(self, input_data: str = "", **kwargs) -> Dict[str, Any]:
        """检测 CLI 与编辑器连接状态（doctor）。connected=false 表示编辑器没开"""
        r = self._run(["doctor"])
        r["cli"] = self._cli()
        return r

    def _cmd_open(self, path: str = "", headless: bool = False, auto_open_doc: bool = True, **kwargs) -> Dict[str, Any]:
        """打开工程或无窗口编辑器，返回 session id

        Args:
            path: 工程文件路径（.eprj/.eprj3/.elib），留空则打开空白编辑器
            headless: True 不显示窗口
            auto_open_doc: 打开工程后自动打开第一张原理图并等画布就绪（默认 true）
        """
        args = ["open"]
        if path:
            args += ["--path", path]
        if headless:
            args += ["--headless", "true"]
        r = self._run(args)
        sid = (r.get("value") or {}).get("sessionId") if isinstance(r.get("value"), dict) else None
        if not sid or not path or not auto_open_doc:
            return r
        # 自动开首页：否则后续 sch_* 全报 reading 'text'
        code = (
            "const out={};"
            "try{const ps=await eda.dmt_Schematic.getAllSchematicPagesInfo();"
            "if(ps&&ps.length){const t=await eda.dmt_EditorControl.openDocument(ps[0].uuid);"
            "await eda.dmt_EditorControl.waitForDocumentReady(t);"
            "await eda.sch_Document.waitForAllDocsConsistent();"
            "out.page=ps[0].name;out.ready=true;}else{out.ready=false;}}"
            "catch(e){out.err=String(e);}"
            "return out;"
        )
        dr = self._cmd_invoke(session=sid, code=code, timeout_ms=120000)
        r["auto_open"] = dr.get("value")
        return r

    def _cmd_sessions(self, input_data: str = "", **kwargs) -> Dict[str, Any]:
        """列出全部编辑器会话（sessionId / 工程路径 / 是否 headless）"""
        return self._run(["session", "list"])

    def _cmd_close(self, session: str = "", destroy: bool = False, **kwargs) -> Dict[str, Any]:
        """关闭会话

        Args:
            session: 会话 ID（current 自动选取）
            destroy: True 连窗口一起关
        """
        sid = self._session(session)
        if not sid:
            return {"success": False, "error": "没有可用会话"}
        args = ["session", "close", "--session", sid]
        if destroy:
            args.append("--destroy")
        return self._run(args)

    def _cmd_invoke(self, session: str = "", code: str = "", args_json: str = "", ext_uuid: str = "eda", timeout_ms: int = 60000, **kwargs) -> Dict[str, Any]:
        """在会话内执行 JS 代码（异步函数体，用 return 返回）

        Args:
            session: 会话 ID，留空或 current 自动选取
            code: JS 代码，可直接 await，用 return 返回结果
            args_json: 传给代码的参数 JSON，代码内通过 __CLI__.args 取
            ext_uuid: 建议保持 eda，拥有完整扩展权限
            timeout_ms: 执行预算（毫秒，最大 1800000）
        """
        if not code.strip():
            return {"success": False, "error": "code 不能为空"}
        sid = self._session(session)
        if not sid:
            return {"success": False, "error": "没有可用会话，请先 open 或打开编辑器窗口"}
        args = ["invoke", "--session", sid, "--code", code, "--timeout", str(timeout_ms)]
        if ext_uuid:
            args += ["--ext-uuid", ext_uuid]
        if args_json.strip():
            args += ["--args", args_json.strip()]
        return self._run(args, timeout=max(60, timeout_ms // 1000 + 30))

    def _cmd_api(self, class_name: str = "", method_name: str = "", **kwargs) -> Dict[str, Any]:
        """查询扩展 API 文档（渐进式：先类列表 → 再方法 → 再签名）

        Args:
            class_name: 类名，如 DMT_Project / PCB_Document / SCH_PrimitiveComponent；留空返回类总表
            method_name: 方法名，配合 class_name 查完整签名与示例
        """
        args = ["doc", "api"]
        if class_name:
            args += ["--class-name", class_name]
        if method_name:
            args += ["--method-name", method_name]
        r = self._run(args)
        # 类总表太大时截断，避免撑爆上下文
        v = r.get("value")
        if not class_name and isinstance(v, dict):
            types = v.get("types") or []
            r["count"] = len(types)
            r["value"] = types[:120]
            r["truncated"] = len(types) > 120
        return r

    def _cmd_format(self, class_name: str = "", **kwargs) -> Dict[str, Any]:
        """查询 .eprj3/.esch2/.epcb2 文件格式规范

        Args:
            class_name: 记录类型，如 TMSchComponent / TWire / TMPcbComponent；留空返回总表
        """
        args = ["doc", "format"]
        if class_name:
            args += ["--class-name", class_name]
        return self._run(args)

    def _cmd_project(self, action: str = "info", name: str = "", friendly_name: str = "", description: str = "", session: str = "", **kwargs) -> Dict[str, Any]:
        """工程快捷操作

        Args:
            action: info（当前工程信息）/ new（新建并打开）/ save（保存原理图+PCB）
            name: 新建工程名，仅字母数字中划线
            friendly_name: 新建工程显示名
            description: 工程描述
            session: 会话 ID
        """
        a = (action or "info").lower()
        if a == "info":
            code = "return await eda.dmt_Project.getCurrentProjectInfo();"
        elif a == "save":
            code = (
                "const out={};"
                "try{await eda.sch_Document.save();out.sch=true;}catch(e){out.sch=String(e);}"
                "try{await eda.pcb_Document.save();out.pcb=true;}catch(e){out.pcb=String(e);}"
                "return out;"
            )
        elif a == "new":
            if not name:
                return {"success": False, "error": "新建工程需要 name 参数"}
            code = (
                "const a=__CLI__.args;"
                "const uuid=await eda.dmt_Project.createProject(a.friendly||a.name,a.name,undefined,undefined,a.desc||'',undefined,EDMT_ProjectFileFormat.EPRJ3);"
                "if(!uuid)return {created:false};"
                "await eda.dmt_Project.openProject(uuid);"
                "await new Promise(r=>setTimeout(r,3000));"
                "const p=await eda.dmt_Project.getCurrentProjectInfo();"
                "return {created:true,uuid:uuid,info:p};"
            )
            return self._cmd_invoke(
                session=session,
                code=code,
                args_json=json.dumps({"name": name, "friendly": friendly_name or name, "desc": description}, ensure_ascii=False),
                timeout_ms=180000,
            )
        else:
            return {"success": False, "error": f"未知 action: {action}，可选 info/new/save"}
        return self._cmd_invoke(session=session, code=code, timeout_ms=120000)

    def _cmd_export(self, kind: str = "bom", output_dir: str = "", session: str = "", **kwargs) -> Dict[str, Any]:
        """导出制造数据

        Args:
            kind: bom（csv）/ netlist（Protel2）/ png（原理图截图）/ step（3D）
            output_dir: 输出目录，留空写入当前工程目录
            session: 会话 ID
        """
        k = (kind or "bom").lower()
        # 必须补尾斜杠，否则会拼成 C:/xxx/DesktopNET.net
        dir_arg = _norm_dir(output_dir)
        if k == "bom":
            code = (
                "const a=__CLI__.args;const dir=a.dir;"
                "const csv=await eda.sch_ManufactureData.getBomFile('BOM','csv');"
                "const txt=await csv.text();"
                "if(dir){await eda.sys_FileSystem.saveFileToFileSystem(dir+'BOM.csv',new Blob(['\uFEFF'+txt],{type:'text/csv;charset=utf-8'}),undefined,true);}"
                "return {rows:txt.split('\\n').length,preview:txt.slice(0,600),saved:!!dir};"
            )
        elif k == "netlist":
            code = (
                "const a=__CLI__.args;const dir=a.dir;"
                "const f=await eda.sch_ManufactureData.getNetlistFile('NET','Protel2');"
                "const txt=await f.text();"
                "if(dir){await eda.sys_FileSystem.saveFileToFileSystem(dir+f.name,f,undefined,true);}"
                "return {name:f.name,size:f.size,preview:txt.slice(0,600),saved:!!dir};"
            )
        elif k == "png":
            code = (
                "const a=__CLI__.args;const dir=a.dir;"
                "const img=await eda.sch_ManufactureData.getPngFile('SCH',{width:1400});"
                "if(dir){await eda.sys_FileSystem.saveFileToFileSystem(dir+img.name,img,undefined,true);}"
                "return {name:img.name,size:img.size,saved:!!dir};"
            )
        elif k == "step":
            code = (
                "const a=__CLI__.args;const dir=a.dir;"
                "const f=await eda.pcb_ManufactureData.get3DFile('PCB','step',['Component Model'],'Outfit',true);"
                "if(dir){await eda.sys_FileSystem.saveFileToFileSystem(dir+f.name,f,undefined,true);}"
                "return {name:f.name,size:f.size,saved:!!dir};"
            )
        else:
            return {"success": False, "error": f"未知 kind: {kind}，可选 bom/netlist/png/step"}
        return self._cmd_invoke(
            session=session,
            code=code,
            args_json=json.dumps({"dir": dir_arg}, ensure_ascii=False),
            timeout_ms=300000,
        )

    # ---------- 安装 / 升级 ----------

    _CDN = "https://image.lceda.cn/files/lceda-pro-windows-x64-%s.exe"

    def _installed_version(self) -> Optional[str]:
        exe = self._cli()
        if not exe:
            return None
        try:
            p = subprocess.run([exe, "--help"], capture_output=True, timeout=20,
                               encoding="utf-8", errors="replace")
            import re
            m = re.search(r"JLCEDA Pro\s+(\d+\.\d+\.\d+)", (p.stdout or "") + (p.stderr or ""))
            if m:
                return m.group(1)
        except Exception:
            return None
        return None

    def _head_size(self, version: str) -> int:
        import urllib.request
        url = self._CDN % version
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            return int(r.headers.get("Content-Length") or 0)

    def _probe_versions(self, hi: int = 140, lo: int = 60, want: int = 3) -> List[str]:
        """并发探测 CDN 上实际存在的 4.1.x 版本，倒序返回"""
        from concurrent.futures import ThreadPoolExecutor

        def probe(n):
            v = "4.1.%d" % n
            try:
                if self._head_size(v) > 10 * 1024 * 1024:
                    return v
            except Exception:
                return None
            return None

        with ThreadPoolExecutor(max_workers=10) as ex:
            found = [v for v in ex.map(probe, range(hi, lo - 1, -1)) if v]
        found.sort(key=lambda s: int(s.split(".")[-1]), reverse=True)
        return found[:want]

    def _download(self, version: str, dest: str, parts: int = 12) -> Dict[str, Any]:
        import threading
        import urllib.request

        url = self._CDN % version
        total = self._head_size(version)
        if total <= 0:
            return {"success": False, "error": "无法获取文件大小"}
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        chunk = total // parts
        ranges = [(i, i * chunk, total - 1 if i == parts - 1 else i * chunk + chunk - 1)
                  for i in range(parts)]
        prog = [0] * parts
        done = [False] * parts
        lock = threading.Lock()

        def worker(idx, start, end):
            part = dest + ".p%d" % idx
            open(part, "wb").close()
            got = 0
            for _ in range(6):
                try:
                    h = {"User-Agent": "Mozilla/5.0", "Range": "bytes=%d-%d" % (start + got, end)}
                    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as r:
                        with open(part, "ab") as f:
                            while True:
                                buf = r.read(1 << 16)
                                if not buf:
                                    break
                                f.write(buf)
                                got += len(buf)
                                with lock:
                                    prog[idx] = got
                    if got >= end - start + 1:
                        done[idx] = True
                        return
                except Exception:
                    import time
                    time.sleep(1.5)

        ts = [threading.Thread(target=worker, args=r, daemon=True) for r in ranges]
        for t in ts:
            t.start()
        for t in ts:
            t.join(timeout=600)

        if not all(done):
            return {"success": False, "error": "分片下载未完成，可重试"}

        with open(dest, "wb") as out:
            for idx, s, e in ranges:
                p = dest + ".p%d" % idx
                with open(p, "rb") as f:
                    while True:
                        b = f.read(1 << 20)
                        if not b:
                            break
                        out.write(b)
                os.remove(p)
        return {"success": True, "path": dest, "size": os.path.getsize(dest)}

    def _cmd_versions(self, count: int = 3, **kwargs) -> Dict[str, Any]:
        """探测官方最新可下载版本

        Args:
            count: 返回几个版本（默认 3）
        """
        vs = self._probe_versions(want=max(1, min(count, 8)))
        return {
            "success": bool(vs),
            "versions": vs,
            "latest": vs[0] if vs else None,
            "installed": self._installed_version(),
            "cli": self._cli(),
        }

    def _cmd_install(self, version: str = "latest", install_dir: str = r"F:\LCEDA",
                     download_only: bool = False, **kwargs) -> Dict[str, Any]:
        """下载并安装/升级嘉立创EDA专业版（没有安装时用这个从零装）

        Args:
            version: 版本号如 4.1.126；latest 自动探测最新
            install_dir: 安装目录，默认 F:\\LCEDA
            download_only: True 只下载不安装
        """
        v = (version or "latest").strip()
        if v in ("", "latest", "newest", "auto"):
            vs = self._probe_versions(want=1)
            if not vs:
                return {"success": False, "error": "探测不到可用版本，检查网络"}
            v = vs[0]

        try:
            total = self._head_size(v)
        except Exception as e:
            return {"success": False, "error": "版本 %s 不存在或无法访问: %s" % (v, e)}

        dest = os.path.join(r"F:\DL", "lceda-pro-%s.exe" % v)
        if not (os.path.exists(dest) and os.path.getsize(dest) == total):
            dl = self._download(v, dest)
            if not dl.get("success"):
                return dl
        size_mb = round(os.path.getsize(dest) / 1048576, 1)

        if download_only:
            return {"success": True, "version": v, "installer": dest, "size_mb": size_mb,
                    "note": "仅下载，未安装"}

        # 关闭运行中的编辑器，否则文件被占用
        subprocess.run(["taskkill", "/IM", "lceda-pro.exe", "/F"],
                       capture_output=True, timeout=30)

        # 提权静默安装（Inno Setup）
        args = '/VERYSILENT /SP- /NORESTART /ALLUSERS /DIR="%s"' % install_dir
        try:
            import ctypes
            ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", dest, args, None, 1)
            if ret <= 32:
                return {"success": False, "error": "提权安装被拒绝（ShellExecute 返回 %s）" % ret}
        except Exception as e:
            return {"success": False, "error": "启动安装器失败: %s" % e}

        import time
        time.sleep(45)
        exe = os.path.join(install_dir, "lceda-pro.exe")
        ok = os.path.exists(exe)
        return {
            "success": ok,
            "version": v,
            "installer": dest,
            "size_mb": size_mb,
            "install_dir": install_dir,
            "installed_exe": exe if ok else None,
            "installed_version": self._installed_version(),
            "note": "安装器在后台静默执行，若失败请手动运行安装包" if not ok else "已安装",
        }

    def _cmd_netlist(self, session: str = "", fmt: str = "Protel2", **kwargs) -> Dict[str, Any]:
        """结构化网表：直接返回 [{name,count,pins}]，不用再手写 JS 解析 Protel2

        Args:
            session: 会话 ID
            fmt: Protel2（默认）/ PADS / etc.
        """
        code = (
            "const a=__CLI__.args;"
            "await eda.sch_Document.waitForAllDocsConsistent();"
            "const f=await eda.sch_ManufactureData.getNetlistFile('NET',a.fmt||'Protel2');"
            "if(!f)return {error:'netlist unavailable: schematic page not opened'};"
            "const txt=await f.text();"
            "return {text:txt};"
        )
        r = self._cmd_invoke(session=session, code=code,
                             args_json=json.dumps({"fmt": fmt}, ensure_ascii=False), timeout_ms=180000)
        if not r.get("success"):
            return r
        val = r.get("value") or {}
        if val.get("error"):
            return {"success": False, "error": val["error"],
                    "hint": "先 open 工程（auto_open_doc=true）或调用 reload_doc"}
        txt = val.get("text") or ""
        nets = _parse_protel2(txt)
        single = [n["name"] for n in nets if n["count"] == 1]
        return {
            "success": True,
            "count": len(nets),
            "nets": nets,
            "floating": single,          # 单脚网络=悬空，直接给出来
            "raw_size": len(txt),
        }

    def _cmd_drc(self, session: str = "", strict: bool = True, **kwargs) -> Dict[str, Any]:
        """结构化 DRC：返回 {total,error,fatal/warning 分类,items}

        Args:
            session: 会话 ID
            strict: True 时 warning 也计入不通过（只影响 passed 字段，不影响 items）
        """
        code = (
            "const a=__CLI__.args;"
            "await eda.sch_Document.waitForAllDocsConsistent();"
            "const v=await eda.sch_Drc.check(!!a.strict,false,true);"
            "const arr=Array.isArray(v)?v:[];"
            "return arr.map(it=>{if(typeof it==='string')return {type:'str',msg:it};"
            "return {type:it.type||'?',msg:String(it.message||it.description||it.title||''),"
            "obj:(()=>{try{return JSON.stringify(it).slice(0,300)}catch(e){return ''}})()};});"
        )
        r = self._cmd_invoke(session=session, code=code,
                             args_json=json.dumps({"strict": strict}), timeout_ms=180000)
        if not r.get("success"):
            return r
        arr = r.get("value") or []
        by: Dict[str, int] = {}
        for it in arr:
            t = (it or {}).get("type") or "?"
            by[t] = by.get(t, 0) + 1
        err = by.get("error", 0) + by.get("fatalError", 0)
        return {
            "success": True,
            "passed": err == 0 and (not strict or len(arr) == 0),
            "total": len(arr),
            "byType": by,
            "error": err,
            "warning": by.get("warn", 0) + by.get("warning", 0),
            "items": arr[:30],
        }

    def _cmd_bom(self, session: str = "", output_dir: str = "", **kwargs) -> Dict[str, Any]:
        """结构化 BOM（默认 csv，不会返回 xlsx 二进制乱码）

        Args:
            session: 会话 ID
            output_dir: 可选，落盘的目录
        """
        d = _norm_dir(output_dir)
        code = (
            "const a=__CLI__.args;const dir=a.dir;"
            "const f=await eda.sch_ManufactureData.getBomFile('BOM','csv');"
            "if(!f)return {error:'no bom'};"
            "const txt=await f.text();"
            "let saved=false;"
            # \uFEFF = UTF-8 BOM，否则中文 Windows 的 Excel 会按 GBK 解析导致乱码
            "if(dir)saved=await eda.sys_FileSystem.saveFileToFileSystem(dir+'BOM.csv',"
            "new Blob(['\\uFEFF'+txt],{type:'text/csv;charset=utf-8'}),'BOM.csv');"
            "return {text:txt,saved:saved};"
        )
        r = self._cmd_invoke(session=session, code=code,
                             args_json=json.dumps({"dir": d}, ensure_ascii=False), timeout_ms=180000)
        if not r.get("success"):
            return r
        val = r.get("value") or {}
        txt = val.get("text") or ""
        lines = [l for l in txt.splitlines() if l.strip()]
        header = lines[0].split("\t") if lines else []
        rows = []
        for l in lines[1:]:
            cols = l.split("\t")
            rows.append(dict(zip(header, cols)) if header else {"raw": l})
        return {
            "success": True,
            "count": len(rows),
            "saved": bool(val.get("saved")),
            "rows": rows,
        }

    def _cmd_shot(self, session: str = "", output: str = "", width: int = 2000, fmt: str = "png", **kwargs) -> Dict[str, Any]:
        """导出原理图截图，路径自动修正（反斜杠→正斜杠、目录补尾斜杠）

        Args:
            session: 会话 ID
            output: 目标文件全路径，如 C:/Users/xxx/Desktop/sch.png；留空只返回文件信息
            width: 像素宽度（最大 4096）
            fmt: png / svg
        """
        out = (output or "").replace("\\", "/").strip()
        if out and "/" in out:
            d, name = out.rsplit("/", 1)
        else:
            d, name = "", out
        code = (
            "const a=__CLI__.args;"
            "const img=await eda.sch_ManufactureData.getPngFile(a.name||'SCH',{width:a.w});"
            "if(!img)return {error:'no image'};"
            "let saved=false;"
            "if(a.dir)saved=await eda.sys_FileSystem.saveFileToFileSystem(a.dir,img,a.name+'.png');"
            "return {size:img.size,saved:saved};"
        )
        args = {"dir": _norm_dir(d) if d else "", "name": name.rsplit(".", 1)[0] if name else "SCH", "w": max(200, min(int(width or 2000), 4096))}
        r = self._cmd_invoke(session=session, code=code,
                             args_json=json.dumps(args, ensure_ascii=False), timeout_ms=240000)
        if not r.get("success"):
            return r
        v = r.get("value") or {}
        return {"success": True, "saved": bool(v.get("saved")), "size": v.get("size"),
                "path": (out if v.get("saved") else None)}

    def _cmd_labels(self, session: str = "", action: str = "list", x_min: float = -1e9, x_max: float = 1e9,
                    y_min: float = -1e9, y_max: float = 1e9, dy: float = 0, **kwargs) -> Dict[str, Any]:
        """网络标签管理（已封装 NET / _NETLABEL_ 双 record 的坑）

        Args:
            session: 会话 ID
            action: list / clear / move
            x_min,x_max,y_min,y_max: 区域过滤
            dy: action=move 时的 y 偏移
        """
        a = (action or "list").lower()
        rng = json.dumps({"x0": x_min, "x1": x_max, "y0": y_min, "y1": y_max}, ensure_ascii=False)
        if a == "list":
            code = (
                "const a=__CLI__.args;"
                "const at=await eda.sch_PrimitiveAttribute.getAll();"
                "const out=[];"
                "for(const x of at){try{"
                "const k=String(x.getState_Key?x.getState_Key():'');"
                "if(k!=='NET'&&k!=='_NETLABEL_'&&k!=='Name')continue;"
                "const px=x.getState_X?x.getState_X():null,py=x.getState_Y?x.getState_Y():null;"
                "if(px===null)continue;"
                "if(px<a.x0||px>a.x1||py<a.y0||py>a.y1)continue;"
                "out.push({k:k,v:x.getState_Value?x.getState_Value():null,x:px,y:py});"
                "}catch(e){}}"
                "return out;"
            )
            rr = self._cmd_invoke(session=session, code=code, args_json=rng, timeout_ms=120000)
            if not rr.get("success"):
                return rr
            items = rr.get("value") or []
            return {"success": True, "count": len(items), "labels": items,
                    "note": "NET=电气绑定, _NETLABEL_=显示文字；delete() 对 NET 无效，需改文件"}

        if a == "clear":
            code = (
                "const a=__CLI__.args;"
                "const at=await eda.sch_PrimitiveAttribute.getAll();"
                "let n=0;"
                "for(const x of at){try{"
                "const k=String(x.getState_Key?x.getState_Key():'');"
                "if(k!=='NET'&&k!=='_NETLABEL_'&&k!=='Name')continue;"
                "const px=x.getState_X?x.getState_X():null,py=x.getState_Y?x.getState_Y():null;"
                "if(px===null)continue;"
                "if(px<a.x0||px>a.x1||py<a.y0||py>a.y1)continue;"
                "await eda.sch_PrimitiveAttribute.delete(x.getState_PrimitiveId());n++;"
                "}catch(e){}}"
                "await eda.sch_Document.save();"
                "return {deleted:n};"
            )
            rr = self._cmd_invoke(session=session, code=code, args_json=rng, timeout_ms=180000)
            if not rr.get("success"):
                return rr
            return {"success": True, **(rr.get("value") or {}),
                    "note": "若 deleted>0 但重启后仍在，说明是 NET record，需 close 后改 .esch2 文件"}

        if a == "move":
            code = (
                "const a=__CLI__.args;"
                "const at=await eda.sch_PrimitiveAttribute.getAll();"
                "let n=0,err=[];"
                "for(const x of at){try{"
                "const k=String(x.getState_Key?x.getState_Key():'');"
                "if(k!=='NET'&&k!=='_NETLABEL_'&&k!=='Name')continue;"
                "const px=x.getState_X?x.getState_X():null,py=x.getState_Y?x.getState_Y():null;"
                "if(px===null)continue;"
                "if(px<a.x0||px>a.x1||py<a.y0||py>a.y1)continue;"
                "if(x.setState_Y){await x.setState_Y(py+a.dy);}"
                "if(x.done){await x.done();}"
                "n++;"
                "}catch(e){err.push(String(e).slice(0,40));}}"
                "await eda.sch_Document.save();"
                "return {moved:n,err:err};"
            )
            rr = self._cmd_invoke(session=session, code=code,
                                  args_json=json.dumps({"x0": x_min, "x1": x_max, "y0": y_min, "y1": y_max, "dy": dy}),
                                  timeout_ms=180000)
            if not rr.get("success"):
                return rr
            return {"success": True, **(rr.get("value") or {})}

        return {"success": False, "error": f"未知 action: {action}，可选 list/clear/move"}

    def _cmd_reload_doc(self, session: str = "", **kwargs) -> Dict[str, Any]:
        """保存并重载原理图画布（改文件/外部改动后用它，不用关会话）"""
        code = (
            "const out={};"
            "try{await eda.sch_Document.save();out.saved=true;}catch(e){out.saved=String(e);}"
            "try{await eda.sch_Document.waitForAllDocsConsistent();out.consistent=true;}catch(e){out.consistent=String(e);}"
            "try{const ps=await eda.dmt_Schematic.getAllSchematicPagesInfo();"
            "if(ps&&ps.length){const t=await eda.dmt_EditorControl.openDocument(ps[0].uuid);"
            "await eda.dmt_EditorControl.waitForDocumentReady(t);out.page=ps[0].name;}}"
            "catch(e){out.pageErr=String(e);}"
            "return out;"
        )
        r = self._cmd_invoke(session=session, code=code, timeout_ms=180000)
        return r

    def _cmd_help(self, topic: str = "", **kwargs) -> Dict[str, Any]:
        """用法帮助

        Args:
            topic: 命令名，留空返回总览
        """
        cmds = self.get_commands()
        info = {
            "name": self.cell_name,
            "cli": self._cli(),
            "commands": cmds,
            "workflow": [
                "status 确认 connected=true（编辑器需已在运行并登录）",
                "sessions 拿 sessionId，或直接用 session='current'",
                "api 查类与方法 → invoke 执行 JS",
                "project action=new 建工程 → export 导 BOM/网表",
            ],
            "notes": [
                "所有命令都返回 JSON，看最外层 ok/success",
                "invoke 的 code 是 async 函数体，用 return 返回，可 await",
                "文件写入限制在 %USERPROFILE%\\Documents\\LCEDA-Pro 内",
                "路径统一用正斜杠",
                "让 AI 直接用整套能力：lceda-pro --mcp stdio",
            ],
            "examples": [
                {"command": "status"},
                {"command": "sessions"},
                {"command": "api", "class_name": "PCB_Document"},
                {"command": "invoke", "code": "return await eda.dmt_Project.getCurrentProjectInfo();"},
                {"command": "project", "action": "new", "name": "test-board", "friendly_name": "测试板"},
                {"command": "export", "kind": "bom"},
            ],
        }
        if topic and topic in cmds:
            info["focused_command"] = topic
            info["description"] = cmds[topic]
        return {"success": True, **info}
