import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'node:path'
import os from 'node:os'

// 环境与数据根跟随 IC_ENV / IC_DATA_ROOT，与 ic/config.py 保持同一套取值。
// 数据在代码仓之外（~/WorkBuddy/IndustryChain-data/<env>/），因此 publicDir 与
// outDir 都指向仓外——否则在 dev 里构建会读到 prod 数据，产出"看着正常、
// 其实数据是别人的"页面。
const ENVS = ['prod', 'dev', 'test'] as const
const env = (process.env.IC_ENV ?? 'prod').trim() || 'prod'
if (!ENVS.includes(env as (typeof ENVS)[number])) {
  throw new Error(`IC_ENV 必须是 ${ENVS.join(' | ')} 之一，实际 ${JSON.stringify(env)}`)
}

const dataRoot = process.env.IC_DATA_ROOT?.trim()
  ? path.resolve(process.env.IC_DATA_ROOT.trim())
  : path.join(os.homedir(), 'WorkBuddy', 'IndustryChain-data')
const base = path.join(dataRoot, env)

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
