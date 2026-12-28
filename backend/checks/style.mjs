// Trusted text transform. Never import the provided program.
import { createHash } from 'node:crypto'
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
const studio = process.argv.includes('--studio')
const ts = createRequire(resolve(studio ? 'frontend/package.json' : '../template/package.json'))(
  'typescript',
)
const {
  source,
  line,
  col,
  ui_id,
  file: sourceFile,
  tag,
  color,
  font_size,
  replacement,
} = JSON.parse(readFileSync(0, 'utf8'))
if (color && !/^#[a-f0-9]{6}$/i.test(color)) throw Error('Not a hex color')
if (font_size && (!Number.isInteger(font_size) || font_size < 9 || font_size > 120))
  throw Error('Invalid size')
const props = [color ? 'color:"' + color + '"' : '', font_size ? 'fontSize:' + font_size : '']
  .filter(Boolean)
  .join(',')
const file = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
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
const identify = locator(file, sourceFile?.replace(/^frontend\//, '') || '')
let patch
function visit(node) {
  if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
    const name = node.tagName.getText(file)
    const id = /^[a-z][a-z0-9-]*$/.test(name) ? identify(node) : null
    const at = file.getLineAndCharacterOfPosition(node.getStart(file))
    if (at.line + 1 === line && at.character + 1 === col && node.tagName.getText(file) === tag) {
      if (ui_id && id !== ui_id) throw Error('Stale element identity')
      if (replacement != null) {
        const children = ts.isJsxElement(node.parent) ? node.parent.children : []
        const text = children[0]
        const literal =
          text && ts.isJsxExpression(text) && text.expression && ts.isStringLiteral(text.expression)
        if (children.length !== 1 || (!ts.isJsxText(text) && !literal))
          throw Error('Dynamic or nested children must be preserved')
        patch = [text.pos, text.end, '{' + JSON.stringify(replacement) + '}']
        return
      }
      if (!props) throw Error('Expected a style')
      const style = node.attributes.properties.find(
        (a) => ts.isJsxAttribute(a) && a.name.getText(file) === 'style',
      )
      if (style) {
        const expr = style.initializer?.expression
        if (!expr) throw Error('Unrecognized style')
        patch = [style.getStart(file), style.end, 'style={{...(' + expr.getText(file) + '),' + props + '}}']
      } else patch = [node.attributes.end, node.attributes.end, ' style={{' + props + '}}']
    }
  }
  ts.forEachChild(node, visit)
}
visit(file)
if (!patch) throw Error('Stale selection')
const [start, end, text] = patch
process.stdout.write(source.slice(0, start) + text + source.slice(end))
