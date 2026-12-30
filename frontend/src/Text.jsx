// React escapes the text, so a reply can never add HTML to the page.
export default function Text({ value }) {
  const lines = value.replace(/^(\s*)[*-] /gm, '$1• ').replace(/^#+ /gm, '')
  return (
    <p className="whitespace-pre-wrap break-words">
      {lines.split(/(\*\*[^*\n]+\*\*)/).map((part, i) => part.startsWith('**') && part.endsWith('**') && part.length > 4
        ? <strong key={i}>{part.slice(2, -2)}</strong> : part)}
    </p>
  )
}
