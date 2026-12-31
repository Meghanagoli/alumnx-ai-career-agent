const isRow = (line) => /^\s*\|.*\|\s*$/.test(line)
const cells = (line) => line.trim().slice(1, -1).split('|').map((cell) => cell.trim())

// Gemini sometimes writes a whole table on one line. This puts each row on its own line.
const ROW_GAP = /\|\s+\|(?=\s*\S)/g
function splitRows(line) {
  const start = line.indexOf('|')
  const squashed = (line.match(ROW_GAP) || []).length >= 2 && (line.slice(0, start).trim() || /\|\s*:?-{3,}/.test(line))
  if (!squashed) return [line]
  const end = line.lastIndexOf('|') + 1
  const rows = line.slice(start, end).replace(ROW_GAP, '|\n|').split('\n')
  return [line.slice(0, start), ...rows, line.slice(end)].filter((part) => part.trim())
}

// React escapes the text, so a reply can never add HTML to the page.
const bold = (text) => text.split(/(\*\*[^*\n]+\*\*)/).map((part, i) =>
  part.startsWith('**') && part.endsWith('**') && part.length > 4 ? <strong key={i}>{part.slice(2, -2)}</strong> : part)

function Table({ lines }) {
  const [head, ...rows] = lines.filter((line) => !/^[\s|:-]+$/.test(line)).map(cells)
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
  for (const line of value.split('\n').flatMap(splitRows)) {
    const table = isRow(line)
    if (blocks.at(-1)?.table !== table) blocks.push({ table, lines: [] })
    blocks.at(-1).lines.push(line)
  }
  return blocks.map(({ table, lines }, i) => {
    if (table && lines.length > 1) return <Table key={i} lines={lines} />
    const text = lines.join('\n').replace(/^(\s*)[*-] /gm, '$1• ').replace(/^#+ /gm, '')
    return text.trim() && <p key={i} className="whitespace-pre-wrap break-words">{bold(blocks.length > 1 ? text.trim() : text)}</p>
  })
}
