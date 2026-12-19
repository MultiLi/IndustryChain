"""产物冒烟检查：不出浏览器，验证构建产物真的是可发布的那个包。

为什么需要它：`vite build` 成功只说明编译通过，不说明产物完整。
真实失效模式：
  - public/data 没被拷进 dist（构建前没跑 web.export）→ 页面打开一片空白
  - base 写成绝对路径 → 发布到子路径时静态资源 404
  - meta.json 缺失 → 页面不知道自己基于哪版数据，也无法显示核验状态
  - 数据文件是空的 → 页面渲染成功但内容为零，看起来像"没有依赖关系"
  - **环境错配** → 在 test 沙盒里构建却读到 prod/别的沙盒数据，页面看着正常但数据是别人的

这些都是"构建成功、发布失败"的坑，只能靠检查产物本身发现。

产物路径跟随 IC_ENV，与 ic/config.py 及 vite.config.ts 保持同一套取值。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ic import config, tables  # noqa: E402

DIST = config.WEB_DIST
ENV = config.ENV

# 前端 data.ts 会读取的数据文件。少任何一个都会让对应视图空白。
REQUIRED_DATA = [
    "nodes.json", "edges.json", "shadow.json", "queue.json",
    "capabilities.json", "capability_edges.json", "holders.json",
    "predictions.json", "assumptions.json", "state_vars.json", "framework.json",
    "candidates.json", "docs.json", "judgment.json", "reviewable.json", "ledger.json",
    "state_groups.json", "evidence.json", "meta.json",
]

failures: list[str] = []
warnings: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        failures.append(msg)


def main() -> int:
    print(f"检查产物 [{ENV}]：{DIST}")
    if not DIST.exists():
        print(f"✘ {DIST} 不存在——请先运行 IC_ENV={ENV} make build")
        return 1

    # 1) 入口与资源
    index = DIST / "index.html"
    check(index.exists(), "缺少 index.html")
    if index.exists():
        html = index.read_text(encoding="utf-8")
        # base:'./' 的约定：资源引用必须是相对路径，否则发布到子路径即 404。
        absolute = re.findall(r'(?:src|href)="(/[^"]*)"', html)
        check(not absolute,
              f"index.html 含绝对路径资源引用 {absolute}——发布到子路径会 404，"
              f"vite base 应为 './'")
        check('id="root"' in html or "id='root'" in html, "index.html 缺少挂载点 #root")

    assets = list((DIST / "assets").glob("*.js")) if (DIST / "assets").exists() else []
    check(bool(assets), "缺少 assets/*.js——构建产物不完整")
    if assets:
        size = sum(p.stat().st_size for p in assets)
        check(size > 10_000, f"assets 体积异常小（{size} 字节），疑似构建未完成")

    # 2) 数据文件齐全且非空
    data_dir = DIST / "data"
    check(data_dir.exists(), "缺少 data/ 目录——构建前未执行 web.export")
    if data_dir.exists():
        for name in REQUIRED_DATA:
            p = data_dir / name
            if not p.exists():
                failures.append(f"缺少数据文件 data/{name}")
                continue
            try:
                payload = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                failures.append(f"data/{name} 不是合法 JSON: {e}")
                continue
            # 空数组是合法状态（能力依赖尚未策展或尚无复核），但必须是"列表"。
            if isinstance(payload, list):
                if not payload:
                    warnings.append(f"data/{name} 为空列表（对应层尚未策展）")
            elif isinstance(payload, dict) and not payload:
                failures.append(f"data/{name} 是空对象——导出异常")

    # 3) meta.json 必须能回答"基于哪版数据"
    meta_p = data_dir / "meta.json" if data_dir.exists() else None
    if meta_p and meta_p.exists():
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        for key in ("built_at", "db_fingerprint", "counts"):
            check(key in meta, f"meta.json 缺少 {key}——无法判断页面基于哪版数据")
        counts = meta.get("counts", {})
        for key in ("nodes", "edges", "core", "provisional",
                    "capability_core", "capability_provisional"):
            check(key in counts, f"meta.json counts 缺少 {key}")
        # 核心断言：节点与边不能是零。零意味着数据管道断了，而不是"产业没有依赖"。
        if counts.get("nodes", 0) == 0:
            failures.append("meta.json 显示 nodes=0——数据管道断裂，不是真实状态")
        if counts.get("edges", 0) == 0:
            failures.append("meta.json 显示 edges=0——数据管道断裂，不是真实状态")
        # 核验状态必须可见：core=0 是当前真实状态，页面必须能展示未核验横幅。
        if counts.get("core", 0) == 0:
            warnings.append(
                f"公司关系 core=0：{counts.get('provisional')} 条公司关系未核验，"
                f"页面会展示未核验横幅（符合当前实情）；"
                f"能力依赖 core={counts.get('capability_core')}"
            )

        # 4) 环境一致性：产物数据必须来自本环境的策展数据。
        #    失效模式：在 test 沙盒里构建却读到 prod 的 web-public/data，
        #    页面看着完全正常，但数据是另一个环境的——最难发现的一类错误。
        n_seed = len(tables.read_table("nodes"))
        e_seed = len(tables.read_table("edges"))
        if n_seed and e_seed:
            check(counts.get("nodes") == n_seed,
                  f"产物 nodes={counts.get('nodes')} 与本环境策展 {n_seed} 不一致"
                  f"——疑似读到了其他环境的数据")
            check(counts.get("edges") == e_seed,
                  f"产物 edges={counts.get('edges')} 与本环境策展 {e_seed} 不一致"
                  f"——疑似读到了其他环境的数据")

    # 4b) 产物必须落在数据根内，不得回流代码仓。
    #     失效模式：vite 配置被改回默认约定，构建产物写进 web/dist，
    #     于是"发布的包"和"数据所在的环境"脱钩，且产物会被 git 误提交。
    check(not DIST.is_relative_to(ROOT),
          f"产物 {DIST} 落在代码仓内——数据与产物应只在 {config.BASE.parent}")

    # 5) 打包体积上限：纯静态包，不应夹带源数据或 node_modules
    total = sum(p.stat().st_size for p in DIST.rglob("*") if p.is_file())
    check(total < 20 * 1024 * 1024, f"产物体积 {total / 1e6:.1f}MB 过大，疑似夹带无关文件")

    for w in warnings:
        print(f"  · {w}")
    if failures:
        print(f"\n✘ 冒烟检查失败 {len(failures)} 项：\n")
        for f in failures:
            print(f"  {f}")
        return 1

    files = sum(1 for p in DIST.rglob("*") if p.is_file())
    print(f"\n✔ 产物检查通过 [{ENV}]：{files} 个文件，{total / 1e6:.2f}MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
