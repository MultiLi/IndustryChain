"""文档入口契约：精简、可移植、链接完整。

锁住三类回归：
  1. README / AGENTS 又长回去（它们是入口，不是字段手册）。
  2. 把本机用户路径写进文档（应使用 <IC_DATA_ROOT>、<worktree-path> 等占位符）。
  3. 文档拆分后留下死链。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENTRY_DOCS = ("README.md", "AGENTS.md")
ALL_DOCS = (
    "README.md",
    "AGENTS.md",
    *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "docs").glob("*.md")),
    *sorted(str(p.relative_to(ROOT)) for p in (ROOT / ".workbuddy").glob("skills/*/SKILL.md")),
)
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")
FORBIDDEN_LOCAL = ("/Users/", "/home/", "~" + "/WorkBuddy")


class EntryDocsStayConcise(unittest.TestCase):
    def test_readme_frames_the_engine_not_the_default_domain(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        title = text.splitlines()[0]
        self.assertIn("可配置", title)
        self.assertNotIn("AI 算力", title)
        self.assertIn("内核不含具体产业", text)
        self.assertIn("domains/<domain>/", text)

    def test_readme_is_an_entry_not_a_manual(self):
        lines = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 160, "README 应收敛为概览与导航；细则放到 docs/")

    def test_agents_is_an_contract_not_a_command_manual(self):
        lines = (ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 160, "AGENTS 只做分流与硬约束；细则放到 docs/ 与 skill")


class DocsArePortableAndLinked(unittest.TestCase):
    def test_docs_do_not_leak_local_home_paths(self):
        for rel in ALL_DOCS:
            text = (ROOT / rel).read_text(encoding="utf-8")
            for bad in FORBIDDEN_LOCAL:
                self.assertNotIn(bad, text, f"{rel} 暴露了本机路径片段 {bad!r}；请用占位符")

    def test_relative_markdown_links_resolve(self):
        for rel in ALL_DOCS:
            path = ROOT / rel
            text = path.read_text(encoding="utf-8")
            for target in LINK_RE.findall(text):
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                clean = target.split("#", 1)[0]
                if not clean:
                    continue
                resolved = (path.parent / clean).resolve()
                self.assertTrue(resolved.exists(), f"{rel} 的相对链接失效：{target}")


if __name__ == "__main__":
    unittest.main()
