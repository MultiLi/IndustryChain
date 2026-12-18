# IndustryChain 本地工作流入口。
#
# 环境：通过 IC_ENV 切换 prod（默认）| test。
#   make ci                  # hermetic 门禁（临时 test 沙盒，本地/GitHub 共用）
#   make ci                  # 与 make test / make idempotent 都是临时数据根
#   make sandbox-reset       # 当前 feature 的隔离 test 沙盒（只操作 test 数据根，端口从 18788 起）
#   make preview ENV=test    # 启动当前 feature 沙盒预览
#   make cd                  # 本地 CD：验证 GitHub CI 绿后部署 prod（8787）
#
# 数据在代码仓之外（数据根由 IC_DATA_ROOT 指定，默认值见 ic/config.py）：
#   prod/                    # 唯一正式环境
#   test/<sandbox-id>/       # 每个 feature/worktree 独立沙盒，合入 main 后清理
#
# 设计原则：
#   - 运行时零第三方依赖，CI 只依赖 Python 本身 + 显式声明的 dev 工具。
#   - 每次门禁在一次性 temp 数据根跑合成种子，不触碰真实 prod / feature 沙盒。
#   - 每个 target 只做一件事，脚本是唯一实现，CI 不另写检查逻辑。
#   - 环境只切数据与产物，不切代码与契约（experts/ domains/ capabilities.toml 共享）。

PY      ?= python3
RUFF    ?= $(shell command -v ruff 2>/dev/null || echo $(PY) -m ruff)
PORT    ?= 8787
ENV     ?= prod
ALLOW_PROD_WRITE ?= 0

# 导出给子进程：python 与 npm 都要看到同一个 IC_ENV，否则数据与产物会错配。
export IC_ENV := $(ENV)
# prod 策展数据默认只读。置 1 表示"我明确要改判断资产"。
export IC_ALLOW_PROD_WRITE := $(ALLOW_PROD_WRITE)

# test 沙盒 id：显式 IC_TEST_SANDBOX 优先，否则跟随当前 git 分支。
ifeq ($(ENV),test)
ifeq ($(origin IC_TEST_SANDBOX),undefined)
IC_TEST_SANDBOX := $(shell $(PY) -c 'from ic import config; print(config.resolve_test_sandbox_id())')
endif
export IC_TEST_SANDBOX
endif

.DEFAULT_GOAL := help

.PHONY: help ci ci-backend ci-web lint arch test check data idempotent typecheck publish build release dist smoke preview env seed \
        sandbox sandbox-reset sandbox-rm sandbox-list sandbox-prune \
        backup backups cd desk desk-goals desk-agent desk-next desk-review desk-status desk-publish clean

help:  ## 列出可用 target
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo ""
	@echo "  当前环境：$(ENV)   切换：make <target> ENV=test|prod"
	@echo "  feature 沙盒：make sandbox-reset / make preview ENV=test / make sandbox-rm"
	@echo "  正式部署（本地执行）：make cd"
	@echo "  prod 写策展数据：make <target> ENV=prod ALLOW_PROD_WRITE=1"
	@echo ""
	@echo "  内容编辑者入口（不碰代码与口径）：make desk"
	@echo "  席位 → 目标映射（agent 第一个调用）：make desk-goals [SEAT=technical|llm_compute|research|macro]"
	@echo "  内容 agent 入口（机器可读清单）：make desk-agent"

# ---------------------------------------------------------------- 门禁

ci:  ## hermetic 全量门禁（临时 test 根，本地与 GitHub CI 共用）
	@$(PY) tools/gate.py all

ci-backend:  ## CI 按需后端门禁：静态/架构/单测/校验/幂等/内容发布闭环（无需 Node）
	@$(PY) tools/gate.py backend

ci-web:  ## CI 按需前端门禁：typecheck + 发布导出 + 构建 + 冒烟
	@$(PY) tools/gate.py web

lint:  ## 静态检查（ruff，不分环境：代码两环境共享）
	@echo "▶ lint"
	@$(RUFF) check ic/ tools/ tests/

arch:  ## 架构约束自检（零依赖、模块隔离、路径真源、纯函数、写入经 store）
	@echo "▶ arch"
	@$(PY) tools/arch_check.py

test:  ## 单元测试（在一次性临时 test 根跑，不碰真实数据）
	@$(PY) tools/gate.py test

check:  ## 结构与语义校验（graph.validate，只读）
	@echo "▶ check [$(ENV)]"
	@$(PY) -m ic check

idempotent:  ## 产物幂等性：一次性临时 test 根连跑两次
	@$(PY) tools/gate.py idempotent

# ---------------------------------------------------------------- 数据

data:  ## 重跑全部 active 能力（全量数据重建；可能写 work/ 队列，CD 不走这里）
	@$(PY) -m ic run-all

# ---------------------------------------------------------------- 前端与发布产物

typecheck:  ## 前端类型检查
	@echo "▶ typecheck"
	@cd web && npm run --silent typecheck

publish:  ## 只读发布链：从当前策展数据重建派生产物与 web-public（不写策展区）
	@echo "▶ publish [$(ENV)]"
	@$(PY) -m ic.desk publish --json

build:  ## 构建前端静态包（outDir 跟随当前环境数据根）
	@echo "▶ build [$(ENV)]"
	@cd web && npm run --silent build

release: publish build smoke  ## 只读发布链 + 前端构建 + 产物冒烟（CD 的构建步骤）

dist: release  ## 兼容旧入口：等同 make release

smoke:  ## 产物冒烟检查（不依赖浏览器）
	@echo "▶ smoke [$(ENV)]"
	@$(PY) tools/smoke_dist.py

preview:  ## 本地服务：prod 默认 127.0.0.1:8787；test 用当前 feature 沙盒端口（18788+）
	@if [ "$(ENV)" = "test" ]; then \
		$(PY) tools/sandbox.py preview; \
	else \
		echo "本地服务 [$(ENV)]：http://127.0.0.1:$(PORT)"; \
		$(PY) -m ic.serve $(PORT); \
	fi

# ---------------------------------------------------------------- 环境与 feature 沙盒

env:  ## 显示当前环境、数据根与沙盒端口
	@$(PY) -c "from ic import config as c; print('环境 :', c.describe()); print('数据 :', c.CURATED); print('产物 :', c.WEB_DIST); print('契约 :', c.DOMAIN_DIR, '(两环境共享)')"
	@if [ "$(ENV)" = "test" ]; then $(PY) tools/sandbox.py show; fi

seed:  ## 重建当前 feature 的 test 沙盒种子（仅支持 ENV=test）
	@if [ "$(ENV)" != "test" ]; then echo "seed 仅支持 test 沙盒：make seed ENV=test"; exit 2; fi
	@$(PY) tools/sandbox.py reset

sandbox:  ## 查看当前 feature 的 test 沙盒（id/路径/端口）
	@$(PY) tools/sandbox.py show

sandbox-reset:  ## 重建当前 feature 的 test 沙盒（分配/保留沙盒端口）
	@$(PY) tools/sandbox.py reset

sandbox-rm:  ## 删除当前 feature 的 test 沙盒（仅 test/<id>，不碰 prod）
	@$(PY) tools/sandbox.py remove

sandbox-list:  ## 列出所有 feature test 沙盒与端口
	@$(PY) tools/sandbox.py list

sandbox-prune:  ## 清理已合入 main 的 feature 沙盒
	@$(PY) tools/sandbox.py prune

# ---------------------------------------------------------------- 交付（本地 CD）

cd:  ## 本地 CD：校验 CI → 备份 → 只读构建 → 切换 → 重启（服务沿用现模式；ALLOW_PROD_WRITE=1 可写）
	@if [ "$(origin ALLOW_PROD_WRITE)" != "file" ]; then \
		IC_CD_ALLOW_PROD_WRITE="$(ALLOW_PROD_WRITE)" $(PY) tools/cd.py; \
	else \
		$(PY) tools/cd.py; \
	fi

# ---------------------------------------------------------------- 内容工作台

desk:  ## 内容编辑者入口（人）：待办、填报指引、核验提交（不改代码、不跑能力、不构建）
	@$(PY) -m ic.desk brief

desk-goals:  ## 席位 → 目标映射（agent 与人的第一个调用）：make desk-goals SEAT=technical|llm_compute|research|macro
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

backup:  ## 备份当前环境策展区（data/ fin/ work/ docs/ raw/，带校验和；只读动作）
	@$(PY) -m tools.backup create

backups:  ## 列出全部备份；校验某一份：make backups VERIFY=<备份名>
	@if [ -n "$(VERIFY)" ]; then $(PY) -m tools.backup verify "$(VERIFY)"; \
	else $(PY) -m tools.backup list; fi

# ---------------------------------------------------------------- 清理

clean:  ## 清掉当前环境可重建缓存（派生库与前端产物）
	@rm -rf $$($(PY) -c 'from ic import config; print(config.DERIVED)')/*.sqlite
	@rm -f $$($(PY) -c 'from ic import config; print(config.MARTS_DB)')
	@rm -rf $$($(PY) -c 'from ic import config; print(config.WEB_DIST)')
	@rm -f web/tsconfig.tsbuildinfo
	@echo "已清理 [$(ENV)] 派生库与前端产物（均可由 make data / make build 重建）"
