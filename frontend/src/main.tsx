import { createRoot } from 'react-dom/client'
import { useState, useEffect } from 'react'
import { X } from 'lucide-react'
import { useApp, restoreAccess } from './api'
import { Workspace } from './workspace'
import { AccessDialog } from './ui/shell'
import { Info } from './ui/Info'
import { Home } from './Home'
import './style.css'

function App() {
  const { settings, project, navigate, warn, error } = useApp()
  const entered = !!settings
  const [info, show] = useState(false)
  useEffect(() => {
    if (!entered) return
    void navigate(location.pathname.split('/p/')[1], false)
    const f = () => void useApp.getState().navigate(location.pathname.split('/p/')[1], false)
    window.addEventListener('popstate', f)
    return () => window.removeEventListener('popstate', f)
  }, [entered, navigate])
  // Browsing is independent of task authorization.
  return (
    <>
      {project ? (
        <Workspace key={project.id} p={project} info={() => show(true)} />
      ) : (
        <Home info={() => show(true)} />
      )}
      {settings && info && <Info settings={settings} close={() => show(false)} />}
      <AccessDialog />
      {error && (
        <div className="toast" role="alert">
          {error}
          <button aria-label="关闭提示" onClick={() => warn('')}>
            <X />
          </button>
        </div>
      )}
    </>
  )
}
restoreAccess()
createRoot(document.getElementById('root')!).render(<App />)
