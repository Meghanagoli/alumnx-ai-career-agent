export default function Logo({ className = 'size-10' }) {
  return (
    <svg viewBox="0 0 40 40" className={className} aria-hidden="true">
      <path d="M12 3h16a9 9 0 0 1 9 9v12a9 9 0 0 1-9 9H17l-8 5v-6.2A9 9 0 0 1 3 24V12a9 9 0 0 1 9-9z" fill="#0b5d52" />
      <path d="M12.5 25.5 20 10l7.5 15.5M15.7 20h8.6" fill="none" stroke="#fff" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="32" cy="8" r="5" fill="#f2b33d" stroke="#fff" strokeWidth="2" />
    </svg>
  )
}
