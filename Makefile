# IndustryChain 本地工作流入口。
#
# 环境：通过 IC_ENV 切换 prod（默认）| dev | test。
#   make ci                  # prod 全量门禁
#   make ci ENV=test         # test 环境门禁（固定小样本，秒级）
#   make data ENV=dev        # 在 dev 重跑全量能力
#
# 数据在代码仓之外（~/WorkBuddy/IndustryChain-data/<env>/，IC_DATA_ROOT 可覆盖）。
# prod 策展数据只读，prod 下 `make data` / `make dist` 会被守卫拒绝——
# 出 prod 报告请显式声明：make dist ENV=prod ALLOW_PROD_WRITE=1
#
# 设计原则：
#   - 运行时零第三方依赖，CI 只依赖 Python 本身 + 显式声明的 dev 工具。
#   - 每个 target 只做一件事，可单独运行也可组合。
#   - 失败即非零退出码，git hooks 与 CI 都靠退出码判断。
#   - 环境只切数据与产物，不切代码与契约（schema/ capabilities.toml 三环境共享）。

PY      ?= python3
RUFF    ?= $(shell command -v ruff 2>/dev/null || echo $(PY) -m ruff)
PORT    ?= 8787
ENV     ?= prod
ALLOW_PROD_WRITE ?= 0

# 导出给子进程：python 与 npm 都要看到同一个 IC_ENV，否则数据与产物会错配。
export IC_ENV := $(ENV)
# prod 策展数据默认只读。置 1 表示"我明确要改判断资产"。
export IC_ALLOW_PROD_WRITE := $(ALLOW_PROD_WRITE)

# 幂等性验证要连跑两次全量能力，必然写 work/ 与派生产物。
# prod 策展区只读，跑不了——所以恒定用 test 环境（固定小样本，可复现、秒级）。
# 这不是绕过守卫：幂等性验证的是"重跑是否稳定"，与数据内容无关。
IDEM_ENV := test
export IC_ENV_IDEMPOTENT := $(IDEM_ENV)

.DEFAULT_GOAL := help

.PHONY: help ci lint arch test check data idempotent typecheck build dist smoke preview env seed backup backups desk desk-goals desk-agent desk-next desk-review desk-status desk-publish clean

help:  ## 列出可用 target
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo ""
	@echo "  当前环境：$(ENV)   切换：make <target> ENV=dev|test|prod"
	@echo "  prod 写策展数据：make <target> ENV=prod ALLOW_PROD_WRITE=1"
	@echo ""
	@echo "  内容编辑者入口（不碰代码与口径）：make desk"
	@echo "  席位 → 目标映射（agent 第一个调用）：make desk-goals [SEAT=technical|research|macro]"
	@echo "  内容 agent 入口（机器可读清单）：make desk-agent"

# ---------------------------------------------------------------- 门禁

ci: lint arch test check idempotent typecheck  ## 全量门禁：提交前必跑
	@echo ""
	@echo "✔ CI 全绿 [$(ENV)]"

lint:  ## 静态检查（ruff，不分环境：代码三环境共享）
	@echo "▶ lint"
	@$(RUFF) check ic/ tools/ tests/

arch:  ## 架构约束自检（零依赖、模块隔离、路径真源、纯函数、写入经 store）
	@echo "▶ arch"
	@$(PY) tools/arch_check.py

test:  ## 单元测试（标准库 unittest，无需安装；含写操作的在 test 环境跑）
	@echo "▶ test [$(IDEM_ENV)]"
	@IC_ENV=$(IDEM_ENV) $(PY) -m unittest discover -s tests -t . -q

check:  ## 结构与语义校验（graph.validate，只读，prod 可跑）
	@echo "▶ check [$(ENV)]"
	@$(PY) -m ic check

idempotent:  ## 产物幂等性：连跑两次，产物必须一致（恒用 test 环境）
	@echo "▶ idempotent [$(IDEM_ENV)]"
	@IC_ENV=$(IDEM_ENV) $(PY) -m unittest discover -s tests -t . -k Idempotency -q

# ---------------------------------------------------------------- 数据

data:  ## 重跑全部 active 能力（重建 derived/ 与产物）
	@$(PY) -m ic run-all

# ---------------------------------------------------------------- 前端

typecheck:  ## 前端类型检查
	@echo "▶ typecheck"
	@cd web && npm run --silent typecheck

build: data  ## 构建前端静态包（先重建数据）
	@cd web && npm run --silent build

# ---------------------------------------------------------------- 交付

dist: build smoke  ## 出包 + 冒烟检查
	@echo ""
	@echo "✔ 产物就绪 [$(ENV)]：$$($(PY) -c 'from ic import config; print(config.WEB_DIST)')"
	@echo "  预览：make preview ENV=$(ENV)"

smoke:  ## 产物冒烟检查（不依赖浏览器）
	@echo "▶ smoke [$(ENV)]"
	@$(PY) tools/smoke_dist.py

preview:  ## 起本地服务（可写回核验结果），默认 127.0.0.1:$(PORT)
	@echo "本地服务 [$(ENV)]：http://127.0.0.1:$(PORT)"
	@$(PY) -m ic.serve $(PORT)

# ---------------------------------------------------------------- 环境

env:  ## 显示当前环境与路径映射
	@$(PY) -c "from ic import config as c; print('环境 :', c.describe()); print('数据 :', c.CURATED); print('产物 :', c.WEB_DIST); print('契约 :', c.SCHEMA, '(三环境共享)')"

seed:  ## 生成 dev/test 种子数据：make seed ENV=test
	@$(PY) tools/seed_env.py $(ENV)

# ---------------------------------------------------------------- 内容工作台

desk:  ## 内容编辑者入口（人）：待办、填报指引、核验提交（不改代码、不跑能力、不构建）
	@$(PY) -m ic.desk brief

desk-goals:  ## 席位 → 目标映射（agent 与人的第一个调用）：make desk-goals SEAT=technical|research|macro
	@$(PY) -m ic.desk goals $(if $(SEAT),--seat $(SEAT),) --json

desk-agent:  ## 内容 agent 入口：机器可读清单（命令、枚举、可写字段、禁令）
	@$(PY) -m ic.desk agent --json

desk-next:  ## 内容待办（按核验预算排序）：make desk-next N=5
	@$(PY) -m ic.desk next $(or $(N),5) --json $(if $(SEAT),--seat $(SEAT),)

desk-review:  ## 盲态复核任务（按席位与缺口）：make desk-review N=5 SEAT=macro
	@$(PY) -m ic.desk reviewable $(or $(N),5) --json $(if $(SEAT),--seat $(SEAT),)

desk-status:  ## 内容进度与空列缺口（JSON）
	@$(PY) -m ic.desk status --json

desk-publish:  ## 内容侧发布：重建派生产物，让刚写的判断在页面上可见（不写策展区）
	@$(PY) -m ic.desk publish --json

# ---------------------------------------------------------------- 备份

backup:  ## 备份当前环境策展区（data/ fin/ work/，带校验和；只读动作，prod 无需放行）
	@$(PY) -m tools.backup create

backups:  ## 列出全部备份；校验某一份：make backups VERIFY=<备份名>
	@if [ -n "$(VERIFY)" ]; then $(PY) -m tools.backup verify "$(VERIFY)"; \
	else $(PY) -m tools.backup list; fi

# ---------------------------------------------------------------- 清理

clean:  ## 清掉可重建的缓存（当前环境的派生库与前端产物）
	@rm -rf $$($(PY) -c 'from ic import config; print(config.DERIVED)')/*.sqlite
	@rm -f $$($(PY) -c 'from ic import config; print(config.MARTS_DB)')
	@rm -rf $$($(PY) -c 'from ic import config; print(config.WEB_DIST)')
	@rm -f web/tsconfig.tsbuildinfo
	@echo "已清理 [$(ENV)] 派生库与前端产物（均可由 make data / make build 重建）"
