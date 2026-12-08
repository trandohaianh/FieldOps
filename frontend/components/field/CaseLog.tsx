"use client";
import type { FormEvent } from "react";
import { Send } from "lucide-react";
import EvidencePanel from "@/components/EvidencePanel";
import api, { type FieldEvent } from "@/lib/api";
import { formatDateTime } from "@/lib/utils";

type Props = {
  caseId: number;
  events: FieldEvent[];
  note: string;
  onNoteChange: (value: string) => void;
  onAddNote: (event: FormEvent<HTMLFormElement>) => void;
};

/** Nhật ký ca sửa (mới nhất lên đầu) và ô ghi nhận kết quả hiện trường. */
export default function CaseLog({ caseId, events, note, onNoteChange, onAddNote }: Props) {
  return (
    <div>
      <h3 className="text-sm font-semibold text-slate-900">Nhật ký ca sửa</h3>
      <form onSubmit={onAddNote} className="mt-2 flex gap-2">
        <input
          value={note}
          onChange={(event) => onNoteChange(event.target.value)}
          className="min-w-0 flex-1 rounded-lg border border-slate-200 px-3 py-2 text-xs"
          placeholder="Ghi nhận kết quả hiện trường..."
        />
        <button
          className="rounded-lg border border-slate-200 px-3 text-slate-600 hover:bg-slate-50"
          aria-label="Lưu ghi chú"
        >
          <Send className="h-4 w-4" />
        </button>
      </form>
      <div className="mt-3 max-h-52 space-y-3 overflow-y-auto">
        {[...events].reverse().map((event) => (
          <div key={event.id} className="flex gap-2">
            <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-indigo-400" />
            <div>
              <p className="text-xs text-slate-700">{event.detail}</p>
              <EvidencePanel
                evidence={event.evidence}
                audit={event.citation_audit}
                checkVersion={async (reference) =>
                  (await api.get(`/field/cases/${caseId}/events/${event.id}/evidence/${encodeURIComponent(reference)}`))
                    .data.document_status
                }
              />
              <p className="mt-1 text-[10px] text-slate-400">{formatDateTime(event.created_at)}</p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
