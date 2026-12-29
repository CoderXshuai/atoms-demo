import { useEffect, useRef } from 'react'
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api.js'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker.js?worker'
import 'monaco-editor/esm/vs/basic-languages/typescript/typescript.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/css/css.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/html/html.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/markdown/markdown.contribution.js'

self.MonacoEnvironment = { getWorker: () => new EditorWorker() }
export default function Viewer({
  file,
  value,
  before,
  line,
}: {
  file: string
  value: string
  before?: string
  line: number
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const lang = (
      {
        tsx: 'typescript',
        ts: 'typescript',
        js: 'typescript',
        css: 'css',
        py: 'python',
        md: 'markdown',
        html: 'html',
        json: 'json',
      } as Record<string, string>
    )[file.split('.').pop()!]
    const model = monaco.editor.createModel(value, lang)
    const options: monaco.editor.IStandaloneEditorConstructionOptions = {
      readOnly: true,
      domReadOnly: true,
      automaticLayout: true,
      minimap: { enabled: false },
      scrollBeyondLastLine: false,
      fontSize: 13,
      padding: { top: 14 },
      wordWrap: 'on',
      renderLineHighlight: 'none',
      lineNumbersMinChars: 3,
    }
    if (before !== undefined) {
      const original = monaco.editor.createModel(before, lang)
      const diff = monaco.editor.createDiffEditor(ref.current!, {
        ...options,
        renderSideBySide: false,
        originalEditable: false,
      })
      diff.setModel({ original, modified: model })
      return () => {
        diff.dispose()
        model.dispose()
        original.dispose()
      }
    }
    const ed = monaco.editor.create(ref.current!, { ...options, model })
    if (line > 0) {
      ed.setPosition({ lineNumber: line, column: 1 })
      ed.revealLineInCenter(line)
      ed.createDecorationsCollection([
        {
          range: new monaco.Range(line, 1, line, 1),
          options: { isWholeLine: true, className: 'source-focus' },
        },
      ])
    }
    return () => {
      ed.dispose()
      model.dispose()
    }
  }, [file, value, before, line])
  return <div className="viewer" ref={ref} />
}
