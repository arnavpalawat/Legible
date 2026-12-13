import { createFileRoute } from '@tanstack/react-router'

export const Route = createFileRoute('/')({ component: Home })

function Home() {
  return (
    <main className="p-8">
      <h1 className="text-4xl font-bold">Legible for Teams</h1>
      <h2 className="mt-4 text-lg font-semibold">Studio</h2>
      <p className="mt-1">30 store scans a month, with ranked fixes for every scan.</p>
      <p className="mt-1">$39 / month</p>
      <a className="mt-4 inline-block bg-black px-4 py-2 text-white" href="https://whop.com/checkout/plan_zgIoAZRZu6LCl">
        Buy now
      </a>
    </main>
  )
}
