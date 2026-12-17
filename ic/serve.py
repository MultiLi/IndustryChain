"""本地服务：静态前端 + 核验写回接口。

    python3 -m ic.serve [端口]        默认 8787，仅绑定 127.0.0.1

发布版是纯静态的，没有这些接口，前端会自动进入只读模式。
本地与发布共用同一份 dist 产物——你测的就是发布的那个包。

接口：
    GET  /api/ping     -> {"mode":"local"}
    GET  /api/raw/<raw_id>/text -> {"ok":true,"id":...,"text":"...","length":N}（按需读全文，校验哈希）
    POST /api/verify   -> {"ok":true} | {"ok":false,"error":"..."}

写回语义全部委托 `ic/content.py`——网页与命令行工作台（`python3 -m ic.desk`）
共用同一份判断，避免"网页能核验、命令行另一套口径"的双份真源。
语义说明见 `ic/content.py`。

**prod 下核验写回会被 store 守卫拒绝**（策展数据只读）。要在 prod 核验，
必须以 `IC_ALLOW_PROD_WRITE=1` 启动——那是明确的"我要写判断资产"声明。
判断写 prod 是默认做法；test 是 feature 隔离沙盒，只用于隔离试验。
"""
from __future__ import annotations

import json
import subprocess
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from . import config, content, store
from . import raw as raw_evidence

DIST = config.WEB_DIST
# 前端数据的 URL 前缀与导出子目录名。web.export 写 WEB_PUBLIC/<DATA_DIR>/，
# vite 构建时把 publicDir 原样拷进 dist——两者同名同结构，才能对位 overlay。
DATA_DIR = config.DATA_DIR
VALID_DECISIONS = content.VALID_DECISIONS


def _refresh() -> tuple[bool, str]:
    """重建派生库再导出。

    派生库是缓存，核验写回后必须重建——否则 edge_current 视图里的 bucket
    仍是旧值，前端会出现「队列里已移出、图上仍标未核验」的矛盾状态。

    注意这里**不需要**重新构建前端：`web.export` 写的是 web-public/data/，
    而 `Handler` 对 /data/*.json 优先读 web-public（见 do_GET）。vite 只是把
    publicDir 原样拷进 dist，产物里的那份是构建期快照——写回后若仍读 dist，
    会出现「保存成功、刷新后页面不变」的假成功。

    链路取自 `config.PUBLISH_CHAIN` 而非在这里另列一份：另列一份必然漂移。
    漂移的失效模式很隐蔽——网页核验后「概览」数字更新了，但「框架」「文档」
    页仍是旧数据，因为那两份产物根本不在硬编码的链里。
    """
    # 与 desk.publish 共用同一份白名单：发布只重建派生产物，绝不写 work/ 等策展区。
    # 核验队列是派生任务清单，但历史约定归架构侧 make data 重建；这里不能偷偷多跑一步，
    # 否则命令行与网页写回后的队列状态会分叉。
    chain = list(config.PUBLISH_CHAIN)
    r = subprocess.run(
        [sys.executable, "-m", "ic", "run", *chain],
        cwd=config.ROOT, capture_output=True, text=True, check=False,
    )
    if r.returncode != 0:
        return False, (r.stdout + r.stderr).strip()[-600:]
    return True, ""


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(DIST), **kw)

    def log_message(self, fmt, *args):  # 降噪
        if self.path.startswith("/api/"):
            sys.stderr.write(f"  {self.command} {self.path}\n")

    def _json(self, code: int, body: dict) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _serve_fresh_data(self, rel: str) -> bool:
        """/data/*.json 优先读 web-public（导出真源），回落 dist（构建期快照）。

        失效模式：`web.export` 写 web-public/data/，vite 构建时把 publicDir
        原样拷进 dist/data/。若只读 dist，核验写回后接口返回 ok、SQLite 与派生库
        都已更新，但页面刷新仍是旧数据——用户会以为保存没生效，甚至重复提交。
        两者本应同源，优先读真源即可让写回即时可见，无需为一次核验重跑 vite。
        """
        prefix = DATA_DIR + "/"
        if not rel.startswith(prefix):
            return False
        name = rel[len(prefix):]
        if not name.endswith(".json") or "/" in name or ".." in name:
            return False
        fresh = config.WEB_PUBLIC / DATA_DIR / name
        if not fresh.is_file():
            return False
        raw = store.read_bytes(fresh)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)
        return True

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/ping":
            return self._json(200, {"mode": "local"})
        if path.startswith("/api/raw/"):
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "raw" and parts[3] == "text":
                rid = parts[2]
                try:
                    text = raw_evidence.extract_text(rid)
                except raw_evidence.RawError as e:
                    return self._json(400, {"ok": False, "error": str(e)})
                return self._json(200, {"ok": True, "id": rid, "text": text, "length": len(text)})
            return self._json(404, {"ok": False, "error": "未知原始凭证接口"})
        if path.startswith("/data/") and self._serve_fresh_data(path.lstrip("/")):
            return None
        return super().do_GET()

    def do_POST(self):
        route = self.path.split("?")[0]
        if route not in ("/api/verify", "/api/review"):
            return self._json(404, {"ok": False, "error": "未知接口"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._json(400, {"ok": False, "error": "请求体不是合法 JSON"})

        try:
            if route == "/api/verify":
                edge_id = str(body.get("edge_id", "")).strip()
                tier = str(body.get("tier", "company")).strip() or "company"
                seat = str(body.get("seat", "")).strip()
                excerpt = str(body.get("evidence_excerpt", "")).strip()
                reviewer = str(body.get("reviewer", "")).strip()
                decision = str(body.get("decision", "")).strip()
                raw_id = str(body.get("raw", "") or body.get("raw_id", "")).strip()
                if not edge_id:
                    return self._json(400, {"ok": False, "error": "缺少 edge_id"})
                message = content.verify(tier, edge_id, decision, excerpt, reviewer, seat,
                                         raw_id=raw_id)
            else:
                ref_id = str(body.get("ref_id", "")).strip()
                if not ref_id:
                    return self._json(400, {"ok": False, "error": "缺少 ref_id"})
                message = content.review(
                    str(body.get("tier", "company")).strip() or "company",
                    ref_id,
                    str(body.get("verdict", "")).strip(),
                    str(body.get("reviewer", "")).strip(),
                    str(body.get("reason", "")).strip(),
                    str(body.get("note", "")).strip(),
                    str(body.get("scope", "")).strip(),
                    str(body.get("specialty", body.get("domain", ""))).strip(),
                    str(body.get("seat", "")).strip(),
                )
        except content.ContentError as e:
            return self._json(400, {"ok": False, "error": str(e)})
        except SystemExit as e:
            # prod 只读守卫在写入口抛 SystemExit。转成 403 而非让进程退出——
            # 否则前端会看到连接断开，却不知道是因为只读。
            return self._json(403, {"ok": False, "error": str(e)})
        ok, err = _refresh()
        if not ok:
            return self._json(500, {"ok": False, "error": f"写回成功但重建失败：{err}"})
        return self._json(200, {"ok": True, "message": message})


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    store.ensure_layout()
    if not (DIST / "index.html").exists():
        print(f"未找到 {DIST}/index.html，请先执行：make release ENV={config.ENV}")
        return 1
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"IndustryChain 本地服务  http://127.0.0.1:{port}")
    print(f"环境: {config.describe()}")
    if config.ENV == "prod" and not config.prod_write_allowed():
        print("核验写回已禁用（prod 策展数据只读）。写判断请带 IC_ALLOW_PROD_WRITE=1 启动。")
    print("仅监听 127.0.0.1；Ctrl+C 结束")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
