"use client";
import type { FormEvent } from "react";
import { BookOpen, Send, ShieldAlert } from "lucide-react";
import AnswerTierBadge from "@/components/AnswerTierBadge";
import EvidencePanel from "@/components/EvidencePanel";
import MarkdownContent from "@/components/MarkdownContent";
import type { AnswerTier, EvidenceBundle } from "@/lib/api";

export type AssistantEvidence = EvidenceBundle & { answer_tier?: AnswerTier | null };

type Props = {
  question: string;
  onQuestionChange: (value: string) => void;
  onAsk: (event: FormEvent<HTMLFormElement>) => void;
  busy: boolean;
  answer: string;
  evidence: AssistantEvidence;
};

/** Trợ lý theo tri thức đội cho ca đang chọn: câu trả lời kèm tầng trả lời và bằng chứng. */
export default function CaseAssistantPanel({ question, onQuestionChange, onAsk, busy, answer, evidence }: Props) {
  return (
    <div className="rounded-xl border border-indigo-100 bg-indigo-50/60 p-4">
      <div className="flex items-center gap-2 text-sm font-semibold text-indigo-950">
        <BookOpen className="h-4 w-4" /> Trợ lý theo tri thức đội
      </div>
      <p className="mt-1 text-xs leading-5 text-indigo-900/70">
        Tra cứu tài liệu kỹ thuật gắn với model và triệu chứng của ca này. Trợ lý chỉ đưa gợi ý có căn cứ.
      </p>
      <form onSubmit={onAsk} className="mt-3 flex gap-2">
        <input
          value={question}
          onChange={(event) => onQuestionChange(event.target.value)}
          className="min-w-0 flex-1 rounded-lg border border-indigo-100 bg-white px-3 py-2 text-xs outline-hidden focus:border-indigo-400"
          placeholder="Hỏi về bước kiểm tra tiếp theo..."
        />
        <button
          disabled={busy}
          className="rounded-lg bg-indigo-600 px-3 text-white disabled:opacity-50"
          aria-label="Hỏi trợ lý"
        >
          <Send className="h-4 w-4" />
        </button>
      </form>
      {answer && (
        <div className="mt-3 rounded-lg bg-white p-3 text-[13px] leading-6 text-slate-700">
          <AnswerTierBadge tier={evidence.answer_tier} className="mb-1.5" />
          <MarkdownContent content={answer} />
          <EvidencePanel evidence={evidence.evidence} audit={evidence.citation_audit} />
        </div>
      )}
      <p className="mt-2 flex items-center gap-1 text-[10px] text-indigo-900/60">
        <ShieldAlert className="h-3 w-3" /> Không tự động thao tác thiết bị; kỹ thuật viên xác nhận trước khi thực hiện.
      </p>
    </div>
  );
}
