import type { AuditStage } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Step {
  key: AuditStage;
  number: string;
  label: string;
}

const STEPS: Step[] = [
  { key: "input", number: "01", label: "Input" },
  { key: "gate1", number: "02", label: "Gate 1" },
  { key: "gate2", number: "03", label: "Gate 2" },
  { key: "final", number: "04", label: "Final" },
];

const STAGE_INDEX: Record<AuditStage, number> = {
  input: 0,
  gate1: 1,
  gate2: 2,
  final: 3,
};

export default function ProgressBar({ stage }: { stage: AuditStage }) {
  const activeIndex = STAGE_INDEX[stage] ?? 0;

  return (
    <nav
      aria-label="Audit progress"
      className="border-b border-ink/15 bg-paper-100/95"
    >
      <ol className="mx-auto grid max-w-[1500px] grid-cols-2 sm:grid-cols-4">
        {STEPS.map((step, index) => {
          const isComplete = index < activeIndex;
          const isCurrent = index === activeIndex;
          return (
            <li
              key={step.key}
              aria-current={isCurrent ? "step" : undefined}
              className={cn(
                "relative flex items-center gap-3 border-b border-r border-ink/10 px-4 py-3 sm:border-b-0 sm:px-6",
                index % 2 === 1 && "border-r-0 sm:border-r",
                index >= 2 && "border-b-0",
                index === 3 && "sm:border-r-0",
                isCurrent && "bg-paper-50",
              )}
            >
              {isCurrent ? (
                <span
                  aria-hidden="true"
                  className="absolute inset-x-0 bottom-0 h-[3px] bg-redline"
                />
              ) : null}
              <span
                className={cn(
                  "flex h-7 w-7 flex-none items-center justify-center rounded-sm border font-mono text-[11px] font-bold",
                  isCurrent &&
                    "border-redline-dark bg-redline text-paper-50",
                  isComplete && "border-ink bg-ink text-paper-50",
                  !isCurrent && !isComplete && "border-ink/25 text-ink-400",
                )}
              >
                {isComplete ? (
                  <span aria-hidden="true">✓</span>
                ) : (
                  step.number
                )}
              </span>
              <span
                className={cn(
                  "block text-sm font-semibold leading-tight",
                  isCurrent || isComplete ? "text-ink" : "text-ink-400",
                )}
              >
                {step.label}
              </span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
