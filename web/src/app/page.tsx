import { Wordmark } from "@/components/Logo";
import { Hero } from "@/components/Hero";

const STEPS = [
  ["A caregiver says she cannot come.", "Her message is read, and the shift opens up."],
  ["Kinshift works out who to ask.", "Free that night, rested, the right skills, close by. Three people first."],
  ["The first yes is confirmed.", "Exactly one, even when two replies land together. The rest are told it is filled."],
  ["The family hears who is coming.", "If nobody says yes in time, the owner gets the case with the reason."],
];

export default function Landing() {
  return (
    <div className="mx-auto max-w-[1200px] px-4 sm:px-6 lg:px-8">
      <header className="flex h-16 items-center">
        <Wordmark />
      </header>

      <main>
        <Hero />

        <section className="border-t border-border py-12 lg:py-16">
          <h2 className="text-2xl">How a shift gets refilled</h2>
          <ol className="mt-8 grid gap-x-16 gap-y-6 lg:grid-cols-2">
            {STEPS.map(([what, detail], index) => (
              <li key={what} className="flex gap-4">
                <span className="w-6 shrink-0 font-mono text-sm leading-7 text-muted tabular-nums">{index + 1}</span>
                <p className="max-w-[52ch] text-base">
                  <span className="font-medium">{what}</span> <span className="text-muted">{detail}</span>
                </p>
              </li>
            ))}
          </ol>
        </section>
      </main>
    </div>
  );
}
