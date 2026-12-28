import ts from 'typescript'

// Parse the original TypeScript once. Source labels never come from a model.
export function instrument(source) {
  const file = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const edits = []
  function visit(node) {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = node.tagName.getText(file)
      if (/^[a-z][a-z0-9-]*$/.test(tag)) {
        const point = file.getLineAndCharacterOfPosition(node.getStart(file))
        const pos = node.attributes.end
        edits.push({
          pos,
          attr: ' data-atom-line="' + (point.line + 1) + '" data-atom-col="' + (point.character + 1) + '"',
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
  plugins: [
    {
      name: 'atoms-source',
      enforce: 'pre',
      transform(source, id) {
        if (id.replaceAll('\\', '/').endsWith('/src/App.tsx'))
          return { code: instrument(source), map: null }
      },
    },
  ],
}
