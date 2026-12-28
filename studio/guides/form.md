保留输入直至成功。复用同一请求键的幂等性由后端保障。表单使用 label 关联控件，错误区使用 role="alert"。

```tsx
const saving = useRef(false)
async function submit(e: React.FormEvent) {
  e.preventDefault()
  if (saving.current || !title.trim()) return
  saving.current=true
  setError("")
  try { await persist({title:title.trim()});setTitle("") }
  catch { setError("未保存，请检查输入或重试") }
  finally { saving.current=false }
}
```
