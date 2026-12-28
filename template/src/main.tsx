import { createRoot } from 'react-dom/client'
import App from './App'
import './styles.css'
import { start } from './records'
const root = createRoot(document.getElementById('root')!)
start()
  .then(() => root.render(<App />))
  .catch(() => root.render(<p role="alert">无法读取项目数据，请刷新预览。</p>))
