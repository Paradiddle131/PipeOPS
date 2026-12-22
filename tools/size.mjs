// Fails when documents, comments or files outgrow a prototype. Over a limit, cut something; don't raise it.
import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'

const DOC_WORDS = 450
const ALL_DOC_WORDS = 1300
const CODE_LINES = 400
const COMMENT_LINES = 4
const KILOBYTES = 500

const files = execFileSync('git', ['ls-files', '-z'], { encoding: 'utf8' }).split('\0').filter(Boolean)
const over = []
let words = 0
for (const file of files) {
  if (/(^|\/)(package-lock\.json|uv\.lock|LICENSE.*)$/.test(file)) continue
  const bytes = readFileSync(file)
  if (bytes.length > KILOBYTES * 1024) over.push(`${file}: ${Math.round(bytes.length / 1024)} KB, limit ${KILOBYTES}`)
  const text = bytes.toString()
  if (file.endsWith('.md')) {
    const count = text.split(/\s+/).filter(Boolean).length
    words += count
    if (count > DOC_WORDS) over.push(`${file}: ${count} words, limit ${DOC_WORDS}`)
  }
  if (!/\.(tsx?|jsx?|mjs|css|py)$/.test(file)) continue
  const lines = text.split('\n')
  if (lines.length > CODE_LINES) over.push(`${file}: ${lines.length} lines, limit ${CODE_LINES}`)
  let run = 0
  lines.forEach((line, i) => {
    run = /^\s*(\/\/|\/?\*|#(?!!))/.test(line) && !file.endsWith('.css') ? run + 1 : 0
    if (run === COMMENT_LINES + 1) over.push(`${file}:${i + 1}: a comment longer than ${COMMENT_LINES} lines`)
  })
}
if (words > ALL_DOC_WORDS) over.push(`all documents: ${words} words, limit ${ALL_DOC_WORDS}`)
console.log(over.length ? over.join('\n') : `Within limits: ${words} words of documents in ${files.length} files`)
process.exitCode = over.length ? 1 : 0
