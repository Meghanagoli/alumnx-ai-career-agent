// Gemini does not always write the | at the start or end of a row, so both are optional.
const cells = (line) => line.trim().replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim())
const isDivider = (line = '') => line.includes('|') && /-{2,}/.test(line) && /^[\s|:-]+$/.test(line)
const isRow = (line) => /^\s*\|.*\|/.test(line)

// Gemini sometimes writes a whole table on one line. This puts each row on its own line.
const ROW_GAP = /\|\s+\|(?=\s*\S)/g
function splitRows(line) {
  const start = line.indexOf('|')
  const squashed = (line.match(ROW_GAP) || []).length >= 2 && (line.slice(0, start).trim() || /\|\s*:?-{3,}/.test(line))
  if (!squashed) return [line]
  const rows = line.slice(start).replace(ROW_GAP, '|\n|').split('\n')
  // Text after the last | is a cell if the last row is one short. Otherwise it is the sentence after the table.
  const last = rows.pop()
  const end = cells(last).length > cells(rows[0]).length ? last.lastIndexOf('|') + 1 : last.length
  return [line.slice(0, start), ...rows, last.slice(0, end), last.slice(end)].filter((part) => part.trim())
}

// React escapes the text, so a reply can never add HTML to the page.
const bold = (text) => text.split(/(\*\*[^*\n]+\*\*)/).map((part, i) =>
  part.startsWith('**') && part.endsWith('**') && part.length > 4 ? <strong key={i}>{part.slice(2, -2)}</strong> : part)

function Table({ lines }) {
  const [head, ...rows] = lines.filter((line) => !isDivider(line)).map(cells)
  return (
    <div className="my-2 overflow-x-auto rounded-2xl border border-line">
      <table className="w-full text-left text-sm">
        <thead className="bg-canvas"><tr>{head.map((cell, i) => <th key={i} className="px-3 py-2 font-semibold">{bold(cell)}</th>)}</tr></thead>
        <tbody>{rows.map((row, r) => <tr key={r} className="border-t border-line align-top">{row.map((cell, i) => <td key={i} className="min-w-24 px-3 py-2">{bold(cell.replace(/<br\s*\/?>/g, '\n'))}</td>)}</tr>)}</tbody>
      </table>
    </div>
  )
}

export default function Text({ value }) {
  // Groups neighbouring lines into tables and normal text.
  const blocks = []
  const lines = value.split('\n').flatMap(splitRows)
  lines.forEach((line, i) => {
    const inTable = blocks.at(-1)?.table
    // A blank line between two rows does not end the table.
    if (inTable && !line.trim() && isRow(lines[i + 1] || '')) return
    const table = isRow(line) || (line.includes('|') && (inTable || isDivider(lines[i + 1])))
    if (!blocks.length || inTable !== table) blocks.push({ table, lines: [] })
    blocks.at(-1).lines.push(line)
  })
  return blocks.map(({ table, lines }, i) => {
    if (table && lines.length > 1) return <Table key={i} lines={lines} />
    const text = lines.join('\n').replace(/^(\s*)[*-] /gm, '$1• ').replace(/^#+ /gm, '')
    return text.trim() && <p key={i} className="whitespace-pre-wrap break-words">{bold(blocks.length > 1 ? text.trim() : text)}</p>
  })
}
