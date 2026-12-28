// Trusted text transform. Never import the provided program.
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
const ts = createRequire(resolve('../template/package.json'))('typescript')
const { source, line, col, tag, color } = JSON.parse(readFileSync(0, 'utf8'))
if (!/^#[a-f0-9]{6}$/i.test(color)) throw Error('Not a hex color')
const file = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
let patch
function visit(node) {
  if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
    const at = file.getLineAndCharacterOfPosition(node.getStart(file))
    if (at.line + 1 === line && at.character + 1 === col && node.tagName.getText(file) === tag) {
      const style = node.attributes.properties.find(
        (a) => ts.isJsxAttribute(a) && a.name.getText(file) === 'style',
      )
      if (style) {
        const expr = style.initializer?.expression
        if (!expr) throw Error('Unrecognized style')
        patch = [
          style.getStart(file),
          style.end,
          'style={{...(' + expr.getText(file) + '),color:"' + color + '"}}',
        ]
      } else patch = [node.attributes.end, node.attributes.end, ' style={{color:"' + color + '"}}']
    }
  }
  ts.forEachChild(node, visit)
}
visit(file)
if (!patch) throw Error('Stale selection')
const [start, end, text] = patch
process.stdout.write(source.slice(0, start) + text + source.slice(end))
