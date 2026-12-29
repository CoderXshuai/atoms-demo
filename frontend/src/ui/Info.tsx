import { useState, useEffect } from 'react'
import { api, useApp, type Settings } from '../api'
import { Modal } from './shell'

export function Info({ settings, close }: { settings: Settings; close: () => void }) {
  const [pref, change] = useState('')
  const [revisions, setRevisions] = useState<{ revision: number; rules: string }[]>([])
  const warn = useApp((s) => s.warn)
  useEffect(() => {
    api<{ revision: number; rules: string }[]>('/preferences/history')
      .then(setRevisions)
      .catch((e) => warn(e.message))
    api<{ rules: string }>('/preferences')
      .then((x) => change(x.rules))
      .catch((e) => warn(e.message))
  }, [warn])
  return (
    <Modal close={close} title="运行环境">
      <p>测试空间按浏览器会话保存项目，清除 Cookie 后将无法找回。请勿输入密钥或真实个人数据。</p>
      {[
        ['运行方式', settings.hosted ? '云端工作台' : '本机工作台'],
        [
          '模型服务',
          settings.ai
            ? settings.hosted && !settings.official
              ? '由本机 Worker 提供'
              : '已配置'
            : '未配置',
        ],
        ['生成环境', settings.hosted ? 'Vercel Sandbox' : 'Linux 隔离环境'],
        ['工作台数据库', settings.database],
        ['任务访问', '体验码验证'],
        ['QA 自动返修', '每轮最多 2 次'],
      ].map(([name, value]) => (
        <div key={name} className="kv">
          <span>{name}</span>
          <strong>{value}</strong>
        </div>
      ))}
      <p>支持 React、FastAPI 和 PostgreSQL。商品订单示例无需模型即可运行。</p>
      <label>
        个人开发偏好
        {revisions.length > 0 && (
          <select
            aria-label="载入历史偏好"
            value=""
            onChange={(e) => {
              const r = revisions.find((x) => x.revision === Number(e.target.value))
              if (r) change(r.rules)
            }}
          >
            <option value="">载入历史偏好，保存后生效</option>
            {revisions.map((r) => (
              <option key={r.revision} value={r.revision}>
                第 {r.revision} 版 · {r.rules.slice(0, 26) || '空白'}
              </option>
            ))}
          </select>
        )}
        <textarea
          className="rules"
          value={pref}
          maxLength={1600}
          onChange={(e) => change(e.target.value)}
          placeholder="仅对当前访客生效，项目规则优先"
        />
      </label>
      <button
        className="text"
        onClick={() =>
          api('/preferences', { rules: pref }, 'PUT')
            .then(close)
            .catch((e) => warn(e.message))
        }
      >
        保存偏好
      </button>
    </Modal>
  )
}
