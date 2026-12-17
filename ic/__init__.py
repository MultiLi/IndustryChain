"""IndustryChain 主架构：分层数据 + 能力注册 + 统一执行。

层（按"谁写、能否重建"划分）：
    raw/     采集落地，程序写，不可变凭证
    data/    人工策展，人写，判断资产，git 逐行 diff
    derived/ 派生库，程序写，可随时删除重建，不入 git
    marts/   分析产物表，程序写，可重建，入 git（结论留痕）
    reports/ 人读报告，程序写，可重建，入 git
    runs/    执行日志，append-only
    work/    人机协作队列（核验任务），入 git
"""

__version__ = "0.1.0"
