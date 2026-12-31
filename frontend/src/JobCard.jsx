import { ArrowUpRight, Check } from 'lucide-react'

function Score({ value, parts }) {
  const length = 2 * Math.PI * 20
  return (
    <div className="relative grid size-16 shrink-0 place-items-center" title={Object.entries(parts).map(([name, part]) => `${name}: ${part}%`).join('\n')}>
      <svg viewBox="0 0 48 48" className="absolute inset-0 -rotate-90" aria-hidden="true">
        <circle cx="24" cy="24" r="20" fill="none" stroke="var(--color-line)" strokeWidth="3.5" />
        <circle cx="24" cy="24" r="20" fill="none" stroke="var(--color-brand)" strokeWidth="3.5" strokeLinecap="round" strokeDasharray={`${(value / 100) * length} ${length}`} />
      </svg>
      <span className="text-center leading-none"><b className="block text-sm font-semibold tabular-nums">{value}%</b><span className="mt-0.5 block text-[10px] text-muted">match</span></span>
    </div>
  )
}

export default function JobCard({ job }) {
  const place = [job.company, job.location?.replaceAll(' | ', ' / '), job.mode && job.mode.replace(/^./, (c) => c.toUpperCase()), job.experience].filter(Boolean).join(' · ')
  return (
    <li className="rounded-2xl border border-line bg-canvas/60 p-3.5 transition-colors hover:border-brand/30">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-semibold leading-snug">{job.title}</h3>
          {place && <p className="mt-0.5 text-sm text-muted">{place}</p>}
        </div>
        {job.score != null && <Score value={job.score} parts={job.parts} />}
      </div>
      {job.score === null && <p className="mt-2 text-xs text-muted">No match score, because the portal lists no skills for this job.</p>}
      {job.reason && <p className="mt-2 text-sm leading-relaxed">{job.reason}</p>}
      {job.matched?.length > 0 && (
        <p className="mt-3 flex flex-wrap items-center gap-1.5 text-xs"><span className="w-14 text-muted">You have</span>
          {job.matched.map((s) => <span key={s} className="inline-flex items-center gap-1 rounded-full bg-mint px-2 py-0.5 text-brand-dark"><Check size={11} aria-hidden="true" />{s}</span>)}
        </p>
      )}
      {job.missing?.length > 0 && (
        <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs"><span className="w-14 text-muted">Missing</span>
          {job.missing.slice(0, 8).map((s) => <span key={s} className="rounded-full border border-dashed border-muted/50 px-2 py-0.5 text-muted">{s}</span>)}
        </p>
      )}
      {job.link
        ? <a href={job.link} target="_blank" rel="noopener noreferrer" className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-brand hover:underline">View on Alumnx Jobs <ArrowUpRight size={15} aria-hidden="true" /></a>
        : <p className="mt-3 text-xs text-muted">The portal gave no link for this job.</p>}
    </li>
  )
}
