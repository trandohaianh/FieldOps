import { Ban, BookOpen, History, ShieldAlert, Sparkles, type LucideIcon } from "lucide-react";
import type { AnswerTier } from "@/lib/api";
import { cn } from "@/lib/utils";

/**
 * Huy hiệu nhỏ, trung thực: câu trả lời đến từ đâu.
 * Chỉ tầng "AI" gọi mô hình và tính vào hạn mức câu hỏi/ngày (backend/rag/answer_tiers.py).
 * Màu chỉ dùng các lớp đã có bản tối trong app/theme-dark.css (emerald/amber/rose/slate) + primary.
 */
const TIERS: Record<AnswerTier, { label: string; title: string; icon: LucideIcon; className: string }> = {
  llm: {
    label: "AI",
    title: "Mô hình AI viết câu trả lời từ các đoạn tài liệu bên dưới (tính 1 lượt hỏi).",
    icon: Sparkles,
    className: "border-primary/25 bg-primary/10 text-primary",
  },
  cache: {
    label: "Câu trả lời đã có",
    title:
      "Câu hỏi này đã được AI trả lời trên đúng phiên bản tài liệu hiện tại; dùng lại câu trả lời đó, không gọi AI và không tính lượt hỏi.",
    icon: History,
    className: "border-slate-200 bg-slate-50 text-slate-600",
  },
  docs: {
    label: "Trả lời từ tài liệu — không dùng AI",
    title: "Trích nguyên văn đoạn tài liệu khớp rõ với câu hỏi; không gọi AI và không tính lượt hỏi.",
    icon: BookOpen,
    className: "border-emerald-200 bg-emerald-50 text-emerald-700",
  },
  refused: {
    label: "Không đủ tài liệu — không gọi AI",
    title: "Không tìm thấy đoạn tài liệu đủ liên quan nên trợ lý từ chối thay vì đoán; không tính lượt hỏi.",
    icon: Ban,
    className: "border-amber-200 bg-amber-50 text-amber-700",
  },
  blocked: {
    label: "Bộ lọc an toàn đã chặn",
    title:
      "Câu hỏi hoặc câu trả lời bị bộ lọc an toàn (dựa trên quy tắc) chặn. Bộ lọc không bảo đảm an toàn tuyệt đối — hãy hỏi kỹ sư phụ trách.",
    icon: ShieldAlert,
    className: "border-rose-200 bg-rose-50 text-rose-700",
  },
};

export default function AnswerTierBadge({ tier, className }: { tier?: AnswerTier | null; className?: string }) {
  if (!tier || !(tier in TIERS)) return null;
  const { label, title, icon: Icon, className: tone } = TIERS[tier];
  // `relative`: khối chứa của chữ sr-only bên dưới. Thiếu nó, chữ ẩn (position:absolute) lấy khung
  // ScrollArea của chat làm khối chứa, nằm lệch xuống dưới và làm khung đó cuộn được → mở lại hội
  // thoại thì cả vùng tin nhắn trôi lên, khung chat trống (tests/test_web_chat_open.py).
  return (
    <span
      title={title}
      className={cn(
        "relative inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium leading-4",
        tone,
        className,
      )}
    >
      <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>{label}</span>
      <span className="sr-only">. {title}</span>
    </span>
  );
}
