import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'node:path'
import os from 'node:os'
import { execSync } from 'node:child_process'
import { createHash } from 'node:crypto'

// 环境与数据根跟随 IC_ENV / IC_DATA_ROOT / IC_TEST_SANDBOX，与 ic/config.py 保持同一套规则。
// 数据在代码仓之外（~/WorkBuddy/IndustryChain-data/）：prod 固定 prod/；
// test 是 test/<sandbox-id>/，每个 feature 独立，构建产物也落在该沙盒内。
const ENVS = ['prod', 'test'] as const
const env = (process.env.IC_ENV ?? 'prod').trim() || 'prod'
if (!ENVS.includes(env as (typeof ENVS)[number])) {
  throw new Error(`IC_ENV 必须是 ${ENVS.join(' | ')} 之一，实际 ${JSON.stringify(env)}`)
}

const dataRoot = process.env.IC_DATA_ROOT?.trim()
  ? path.resolve(process.env.IC_DATA_ROOT.trim())
  : path.join(os.homedir(), 'WorkBuddy', 'IndustryChain-data')

function sandboxId(): string {
  const explicit = process.env.IC_TEST_SANDBOX?.trim()
  if (explicit) {
    if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(explicit)) {
      throw new Error(`非法 IC_TEST_SANDBOX=${JSON.stringify(explicit)}`)
    }
    return explicit
  }
  let branch = ''
  try {
    branch = execSync('git rev-parse --abbrev-ref HEAD', {
      cwd: path.resolve(__dirname, '..'),
      encoding: 'utf8',
    }).trim()
  } catch {
    branch = ''
  }
  if (!branch || branch === 'HEAD') branch = 'detached'
  let slug = branch.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
  if (!slug) slug = 'default'
  if (slug.length > 48) {
    const digest = createHash('sha256').update(branch).digest('hex').slice(0, 8)
    slug = `${slug.slice(0, 39).replace(/-+$/g, '')}-${digest}`
  }
  return slug
}

const base = env === 'test' ? path.join(dataRoot, 'test', sandboxId()) : path.join(dataRoot, 'prod')

// publicDir：vite 会把这里的文件原样拷进产物。必须与数据同环境。
const publicDir = path.join(base, 'web-public')
const outDir = path.join(base, 'web-dist')

// base 用相对路径：发布到任意子路径都能跑，不依赖部署位置。
export default defineConfig({
  base: './',
  plugins: [react()],
  publicDir,
  build: { outDir, emptyOutDir: true },
})
