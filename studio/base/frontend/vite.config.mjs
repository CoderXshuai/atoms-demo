import ts from 'typescript'
import { createHash } from 'node:crypto'

function locator(file, fileName) {
  const seen = new Map()
  return (node) => {
    const tag = node.tagName.getText(file)
    const attr = node.attributes.properties.find(
      (a) =>
        ts.isJsxAttribute(a) &&
        ['data-ui', 'data-test', 'id'].includes(a.name.getText(file)) &&
        a.initializer &&
        ts.isStringLiteral(a.initializer),
    )
    const base = fileName + '/' + tag + '/' + (attr?.initializer.text || '')
    const n = seen.get(base) || 0
    seen.set(base, n + 1)
    return (
      'ui-' +
      createHash('sha256')
        .update(base + '/' + n)
        .digest('hex')
        .slice(0, 16)
    )
  }
}

// Parse the original TypeScript once. Source labels never come from a model.
export function instrument(source, fileName) {
  const file = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const identify = locator(file, fileName)
  const edits = []
  function visit(node) {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = node.tagName.getText(file)
      if (/^[a-z][a-z0-9-]*$/.test(tag)) {
        const point = file.getLineAndCharacterOfPosition(node.getStart(file))
        const pos = node.attributes.end
        const ui = identify(node)
        const attributes = node.attributes.properties
        const explicit = attributes.some((a) => ts.isJsxAttribute(a) && a.name.getText(file) === 'data-ui')
        const key = attributes.find((a) => ts.isJsxAttribute(a) && a.name.getText(file) === 'key')
          ?.initializer?.expression
        const stable =
          key &&
          ts.isPropertyAccessExpression(key) &&
          ts.isIdentifier(key.expression) &&
          key.name.text === 'id'
        const id =
          (explicit ? '' : ' data-ui="' + ui + '"') +
          ' data-atom-ui="' +
          ui +
          '"' +
          (stable ? ' data-atom-key={' + key.getText(file) + '}' : '')
        edits.push({
          pos,
          attr:
            id +
            ' data-atom-file="' +
            fileName +
            '" data-atom-line="' +
            (point.line + 1) +
            '" data-atom-col="' +
            (point.character + 1) +
            '"',
        })
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(file)
  for (const { pos, attr } of edits.sort((a, b) => b.pos - a.pos)) {
    source = source.slice(0, pos) + attr + source.slice(pos)
  }
  return source
}
export default {
  server: { host: '127.0.0.1', proxy: { '/api': 'http://127.0.0.1:8080' } },
  plugins: [
    {
      name: 'atoms-source',
      enforce: 'pre',
      transform(source, id) {
        const fileName = 'src/' + id.replaceAll('\\', '/').split('/src/').pop()
        if (fileName.endsWith('.tsx')) return { code: instrument(source, fileName), map: null }
      },
    },
  ],
}
