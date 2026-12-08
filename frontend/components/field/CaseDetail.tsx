"use client";
import type { FormEvent } from "react";
import { EmptyState, fadeUp } from "@/components/lively";
import CaseAssistantPanel, { type AssistantEvidence } from "@/components/field/CaseAssistantPanel";
import CaseChecklist from "@/components/field/CaseChecklist";
import { ClosureSummary, CloseCaseDialog } from "@/components/field/CaseClosure";
import CaseDetailsEditor from "@/components/field/CaseDetailsEditor";
import CaseDispatchEditor from "@/components/field/CaseDispatchEditor";
import CaseLog from "@/components/field/CaseLog";
import CasePhotos from "@/components/field/CasePhotos";
import { STATUS_LABEL } from "@/components/field/caseStatus";
import type { FieldCase, FieldMember, FieldStatus } from "@/lib/api";

/** Gửi một thay đổi của ca qua hàng đợi offline của trang (gửi thẳng khi có mạng). */
export type QueueCase = (
  method: "post" | "patch",
  url: string,
  body: Record<string, unknown>,
  label: string,
) => Promise<boolean>;

type Props = {
  item: FieldCase;
  members: FieldMember[];
  isOwner: boolean;
  currentUserId?: number;
  queue: QueueCase;
  /** Hộp thoại biên bản đóng ca (M12) đang mở. */
  closing: boolean;
  onOpenClosing: () => void;
  onCancelClosing: () => void;
  onClosed: () => void;
  onStatusChange: (status: FieldStatus) => void;
  onAssign: (memberId: string) => void;
  /** Trình sửa thông tin/điều phối đã lưu: tải lại dữ liệu. */
  onSaved: () => void;
  checklist: {
    stepTitle: string;
    onStepTitleChange: (value: string) => void;
    onAddStep: (event: FormEvent<HTMLFormElement>) => void;
    onToggleStep: (stepId: number, done: boolean) => void;
  };
  assistant: {
    question: string;
    onQuestionChange: (value: string) => void;
    onAsk: (event: FormEvent<HTMLFormElement>) => void;
    busy: boolean;
    answer: string;
    evidence: AssistantEvidence;
  };
  log: {
    note: string;
    onNoteChange: (value: string) => void;
    onAddNote: (event: FormEvent<HTMLFormElement>) => void;
  };
};

/** Chi tiết ca đang chọn: thông tin bàn giao, checklist, ảnh, công cụ trưởng đội, trợ lý, nhật ký. */
export default function CaseDetail({
  item,
  members,
  isOwner,
  currentUserId,
  queue,
  closing,
  onOpenClosing,
  onCancelClosing,
  onClosed,
  onStatusChange,
  onAssign,
  onSaved,
  checklist,
  assistant,
  log,
}: Props) {
  return (
    <section
      className={`${fadeUp(3).className} overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs`}
      style={fadeUp(3).style}
    >
      <div className="bg-slate-900 p-5 text-white">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="rounded-full bg-white/10 px-2.5 py-1 text-[10px] font-bold tracking-wide">
            CA #{item.id}
          </span>
          <select
            value={item.status}
            onChange={(event) => {
              const next = event.target.value as FieldStatus;
              // M12: đóng ca luôn qua biên bản — chọn "Đã hoàn tất" mở hộp thoại thay vì đổi trạng thái thẳng.
              if (next === "resolved") onOpenClosing();
              else onStatusChange(next);
            }}
            className="rounded-lg border border-white/20 bg-slate-800 px-3 py-2 text-xs text-white"
          >
            {Object.entries(STATUS_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <h2 className="mt-4 text-xl font-bold">{item.title}</h2>
        {/* Serial đã có trong dữ liệu ca nhưng trước đây không hiện ra màn hình.
            Kỹ thuật viên cần nó để xác nhận đang đứng trước đúng thiết bị —
            một nhà có thể có hai modem, và model thì trùng nhau. */}
        <p className="mt-1 text-sm text-slate-300">
          {item.customer_label || "Khách hàng"} · {item.device_model || "Chưa rõ thiết bị"}
        </p>
        {item.serial_number && (
          <p className="mt-1 text-xs font-mono tracking-wide text-slate-400">S/N {item.serial_number}</p>
        )}
        {item.address && <p className="mt-2 text-xs text-slate-300">{item.address}</p>}
      </div>
      {item.closure && (
        <div className="px-5 pt-5">
          <ClosureSummary item={item} />
        </div>
      )}
      {closing && <CloseCaseDialog item={item} onClose={onCancelClosing} onClosed={onClosed} queue={queue} />}
      <div className="grid gap-5 p-5 lg:grid-cols-2">
        <div className="space-y-5">
          <div>
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-slate-900">Thông tin bàn giao</h3>
              <select
                value={item.assigned_to ?? ""}
                onChange={(event) => onAssign(event.target.value)}
                className="max-w-40 rounded-md border border-slate-200 px-2 py-1 text-xs"
              >
                <option value="">Chưa phân công</option>
                {members.map((member) => (
                  <option key={member.user_id} value={member.user_id}>
                    {member.email}
                  </option>
                ))}
              </select>
            </div>
            <p className="mt-2 rounded-xl bg-slate-50 p-3 text-sm leading-6 text-slate-700">{item.symptom}</p>
          </div>
          <CaseChecklist steps={item.steps} {...checklist} />
          <CasePhotos caseId={item.id} currentUserId={currentUserId} isOwner={isOwner} />
          {isOwner && (
            <>
              <CaseDetailsEditor item={item} onSaved={onSaved} queue={queue} />
              <CaseDispatchEditor item={item} onSaved={onSaved} />
            </>
          )}
        </div>
        <div className="space-y-5">
          <CaseAssistantPanel {...assistant} />
          <CaseLog caseId={item.id} events={item.events} {...log} />
        </div>
      </div>
    </section>
  );
}

/** Chỗ của chi tiết ca khi chưa có ca nào được chọn (đội chưa có ca). */
export function CaseDetailPlaceholder() {
  return (
    <div
      className={`${fadeUp(3).className} flex min-h-[350px] flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white text-center`}
      style={fadeUp(3).style}
    >
      <EmptyState art="docs" title="Chi tiết ca sửa" titleAs="h2">
        Chọn một ca để xem chi tiết. Thông tin bàn giao, checklist, tri thức và nhật ký sẽ được gom theo từng ca sửa.
      </EmptyState>
    </div>
  );
}
