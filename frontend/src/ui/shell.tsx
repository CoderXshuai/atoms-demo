import { useState, type ReactNode } from 'react'
import { ArrowRight, Eye, EyeOff, KeyRound, CircleAlert, ChevronDown, X, LoaderCircle } from 'lucide-react'
import { useAccess, useApp, verifyAccess } from '../api'
import * as Dialog from '@radix-ui/react-dialog'

export function Logo() {
  return (
    <button className="brand" onClick={() => void useApp.getState().navigate()} aria-label="Atoms 首页">
      <img src="/atoms.svg" alt="" />
      Atoms<span>DEMO</span>
    </button>
  )
}
export function Modal({
  title,
  variant,
  children,
  close,
}: {
  title: string
  variant?: 'access'
  children: ReactNode
  close?: () => void
}) {
  return (
    <Dialog.Root
      open
      onOpenChange={(v) => {
        if (!v) close?.()
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="shade" />
        <Dialog.Content
          className={variant ? 'modal access-modal' : 'modal'}
          aria-describedby={variant ? 'access-description' : undefined}
          onOpenAutoFocus={(event) => {
            if (variant) {
              event.preventDefault()
              document.getElementById('access-code')?.focus()
            }
          }}
        >
          {variant && (
            <div className="access-brand">
              <img src="/atoms.svg" alt="Atoms" />
            </div>
          )}
          <div className="flex items-center justify-between">
            <Dialog.Title>{title}</Dialog.Title>
            {close && (
              <button className="icon" aria-label="关闭" onClick={close}>
                <X />
              </button>
            )}
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
export function Guest() {
  const { code, status, checking } = useAccess()
  const label = checking ? '验证中' : status
  return (
    <button
      className="guest"
      data-state={label}
      title="查看或修改体验码"
      aria-label={'访客，体验码' + label + '，查看或修改体验码'}
      disabled={checking}
      onClick={() => useAccess.setState({ editing: true, message: '' })}
    >
      <span className="guest-code">{code || '体验码'}</span>
      <span className="guest-status">{label}</span>
      <ChevronDown size={13} />
    </button>
  )
}

export function AccessDialog() {
  const { code, editing, message, checking, resume } = useAccess()
  const [visible, reveal] = useState(false)
  if (!editing) return null
  return (
    <Modal
      variant="access"
      title={resume || !code ? '输入体验码' : '修改体验码'}
      close={
        checking
          ? undefined
          : () => {
              reveal(false)
              useAccess.setState({ editing: false, message: '', resume: undefined })
              resume?.(false)
            }
      }
    >
      <p id="access-description">
        {resume ? '验证后继续当前任务，需求已为你保留。' : '验证成功后，此浏览器会记住你的体验码。'}
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          const value = new FormData(event.currentTarget).get('code')
          if (typeof value === 'string' && value.trim()) {
            reveal(false)
            void verifyAccess(value.trim())
          }
        }}
      >
        <div className="access-field" data-error={!!message}>
          <KeyRound aria-hidden="true" />
          <input
            id="access-code"
            aria-invalid={!!message}
            aria-describedby={message ? 'access-error' : undefined}
            onChange={() => {
              if (message) useAccess.setState({ message: '' })
            }}
            type={visible ? 'text' : 'password'}
            className="min-w-0 flex-1 px-3 py-2 outline-none"
            aria-label="体验码"
            name="code"
            defaultValue={code}
            placeholder="请输入体验码"
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            pattern="[!-~]+"
            title="请输入不含空格的英文、数字或半角符号"
            disabled={checking}
            required
          />
          <button
            type="button"
            className="icon"
            aria-label={visible ? '隐藏体验码' : '显示体验码'}
            onClick={() => reveal(!visible)}
          >
            {visible ? <EyeOff /> : <Eye />}
          </button>
        </div>
        {message && (
          <p role="alert" id="access-error">
            <CircleAlert />
            {message}
          </p>
        )}
        <button className="primary access-submit" type="submit" disabled={checking}>
          {checking ? '正在验证…' : resume ? '验证并继续' : '验证并保存'}
          {checking ? <LoaderCircle className="spin" /> : <ArrowRight />}
        </button>
      </form>
    </Modal>
  )
}
