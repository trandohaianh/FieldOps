"use client";
import type { FormEvent } from "react";
import { Check, Plus } from "lucide-react";
import type { FieldStep } from "@/lib/api";

type Props = {
  steps: FieldStep[];
  stepTitle: string;
  onStepTitleChange: (value: string) => void;
  onAddStep: (event: FormEvent<HTMLFormElement>) => void;
  onToggleStep: (stepId: number, done: boolean) => void;
};

/** Checklist tại hiện trường: bấm một bước để đánh dấu xong / bỏ đánh dấu, thêm bước mới. */
export default function CaseChecklist({ steps, stepTitle, onStepTitleChange, onAddStep, onToggleStep }: Props) {
  return (
    <div>
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-900">Checklist tại hiện trường</h3>
        <span className="text-[11px] text-slate-500">
          {steps.filter((step) => step.status === "done").length}/{steps.length} hoàn tất
        </span>
      </div>
      <div className="mt-2 space-y-2">
        {steps.map((step) => (
          <button
            type="button"
            key={step.id}
            onClick={() => onToggleStep(step.id, step.status === "done")}
            className="flex w-full items-start gap-2 rounded-lg border border-slate-100 p-3 text-left hover:bg-slate-50"
          >
            <span
              className={`mt-0.5 rounded-full p-1 ${step.status === "done" ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-400"}`}
            >
              <Check className="h-3 w-3" />
            </span>
            <span className="flex-1">
              <span
                className={`block text-xs font-semibold ${step.status === "done" ? "text-slate-400 line-through" : "text-slate-800"}`}
              >
                {step.title}
              </span>
              {step.instruction && (
                <span className="mt-1 block text-[11px] leading-4 text-slate-500">{step.instruction}</span>
              )}
              {step.source && <span className="mt-1 block text-[10px] text-indigo-600">Nguồn: {step.source}</span>}
            </span>
          </button>
        ))}
        <form onSubmit={onAddStep} className="flex gap-2">
          <input
            value={stepTitle}
            onChange={(event) => onStepTitleChange(event.target.value)}
            className="min-w-0 flex-1 rounded-lg border border-slate-200 px-3 py-2 text-xs"
            placeholder="Thêm bước checklist..."
          />
          <button
            className="rounded-lg border border-slate-200 px-3 text-slate-600 hover:bg-slate-50"
            aria-label="Thêm bước"
          >
            <Plus className="h-4 w-4" />
          </button>
        </form>
      </div>
    </div>
  );
}
