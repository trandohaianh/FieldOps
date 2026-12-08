"use client";
import { FileText, Plus } from "lucide-react";
import { fadeUp } from "@/components/lively";
import type { DocItem } from "@/lib/api";

type Props = { docs: DocItem[]; isOwner: boolean; onUpload: (file: File | undefined) => void };

/** Kho tri thức dùng chung của đội; chỉ trưởng đội được nạp SOP/manual. */
export default function KnowledgePanel({ docs, isOwner, onUpload }: Props) {
  return (
    <section
      className={`${fadeUp(4).className} rounded-2xl border border-slate-200 bg-white p-5 shadow-xs`}
      style={fadeUp(4).style}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <FileText className="h-4 w-4 text-indigo-600" /> Tri thức dùng chung
          </h2>
          <p className="mt-1 text-xs text-slate-500">{docs.length} tài liệu trong kho của đội</p>
        </div>
        {isOwner && (
          <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50">
            <Plus className="h-3.5 w-3.5" /> Nạp SOP/manual
            <input
              className="hidden"
              type="file"
              accept=".pdf,.docx,.txt,.png,.jpg,.jpeg,.webp"
              onChange={(event) => {
                onUpload(event.target.files?.[0]);
                event.currentTarget.value = "";
              }}
            />
          </label>
        )}
      </div>
      {docs.length > 0 ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {docs.map((doc) => (
            <span
              key={doc.name}
              className="inline-flex max-w-full items-center gap-1.5 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-700"
            >
              <FileText className="h-3.5 w-3.5 shrink-0 text-indigo-500" />
              <span className="truncate">{doc.name}</span>
              <span className="text-slate-400">{doc.chunks}</span>
            </span>
          ))}
        </div>
      ) : (
        <p className="mt-4 rounded-lg bg-slate-50 p-3 text-xs text-slate-500">
          Nạp tài liệu thao tác để trợ lý tìm đúng hướng dẫn. Nội dung sẽ được chia sẻ với các thành viên trong đội.
        </p>
      )}
    </section>
  );
}
