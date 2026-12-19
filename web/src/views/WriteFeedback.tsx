export interface WriteResultInfo {
  message?: string
  error?: string
  code?: string
  published?: boolean
  publishError?: string
}

/**
 * 写回结果反馈：把「写回成功」与「发布失败」分开显示。
 * 与 MCP 返回的 `published` / `publish_error`（以及服务端 message）同语义：
 * 写入已落库但派生重建失败时给出重试发布按钮，避免用户重跑写回造成重复追加。
 */
export default function WriteFeedback({
  result,
  busy,
  onRetryPublish,
  onNeedCredential,
  onDismiss,
}: {
  result: WriteResultInfo | null
  busy?: boolean
  onRetryPublish?: () => void | Promise<void>
  onNeedCredential?: () => void
  onDismiss?: () => void
}) {
  if (!result) return null
  if (result.error) {
    return (
      <div className="note-box warn write-feedback">
        <strong>写入失败{result.code ? ` · ${result.code}` : ''}</strong>
        <span>{result.error}</span>
        {onNeedCredential && result.code && /UNAUTHORIZED|NO_TOKEN|FORBIDDEN/.test(result.code) && (
          <button className="btn ghost sm" onClick={onNeedCredential}>绑定/切换凭证</button>
        )}
        {onDismiss && <button className="btn ghost sm" onClick={onDismiss}>关闭</button>}
      </div>
    )
  }
  const publishFailed = result.published === false || !!result.publishError
  return (
    <div className={publishFailed ? 'note-box warn write-feedback' : 'note-box write-feedback'}>
      {result.message && <strong>{result.message}</strong>}
      {publishFailed ? (
        <>
          <span>
            写回已保存到库，但派生产物重建失败：{result.publishError || '未知发布错误'}。
            不要重跑写回操作，重试发布即可刷新页面数据。
          </span>
          {onRetryPublish && (
            <button className="btn sm" disabled={busy} onClick={() => void onRetryPublish()}>
              {busy ? '发布中…' : '重试发布'}
            </button>
          )}
        </>
      ) : result.published === true ? (
        <span className="dim">已自动重建并发布派生产物，页面数据已刷新。</span>
      ) : null}
      {onDismiss && <button className="btn ghost sm" onClick={onDismiss}>关闭</button>}
    </div>
  )
}
