"use client";
import { Radio, RefreshCw } from "lucide-react";
import { EmptyState, ListSkeleton, SkeletonRegion, fadeUp } from "@/components/lively";
import { STATUS_LABEL, STATUS_STYLE } from "@/components/field/caseStatus";
import type { FieldCase } from "@/lib/api";

type Props = {
  cases: FieldCase[];
  loading: boolean;
  selectedId: number | null;
  onSelect: (id: number) => void;
  onRefresh: () => void;
};

/** Cột trái màn ca: hàng đợi ca sửa của đội. */
export default function CaseQueue({ cases, loading, selectedId, onSelect, onRefresh }: Props) {
  return (
    <section
      className={`${fadeUp(2).className} overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs`}
      style={fadeUp(2).style}
    >
      <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
        <div>
          <h2 className="font-semibold text-slate-900">Hàng đợi ca sửa</h2>
          <p className="mt-1 text-xs text-slate-500">{cases.length} ca trong workspace</p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          className="rounded-lg p-2 text-slate-500 hover:bg-slate-100"
          aria-label="Làm mới"
        >
          <RefreshCw className="h-4 w-4" />
        </button>
      </div>
      <div className="max-h-[690px] overflow-y-auto">
        {loading ? (
          <SkeletonRegion label="Đang tải danh sách ca">
            <ListSkeleton rows={4} />
          </SkeletonRegion>
        ) : cases.length ? (
          cases.map((item) => (
            <button
              type="button"
              key={item.id}
              onClick={() => onSelect(item.id)}
              className={`w-full border-b border-slate-100 p-4 text-left transition hover:bg-slate-50 ${selectedId === item.id ? "bg-indigo-50/70" : ""}`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 items-start gap-3">
                  <div className="mt-0.5 rounded-lg bg-indigo-100 p-2 text-indigo-700">
                    <Radio className="h-4 w-4" />
                  </div>
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold text-slate-900">{item.title}</p>
                    <p className="mt-1 text-xs text-slate-500">
                      #{item.id} · {item.customer_label || "Khách hàng"}
                    </p>
                  </div>
                </div>
                <span
                  className={`shrink-0 rounded-full px-2 py-1 text-[10px] font-semibold ${STATUS_STYLE[item.status]}`}
                >
                  {STATUS_LABEL[item.status]}
                </span>
              </div>
              <p className="mt-3 line-clamp-2 pl-11 text-xs leading-5 text-slate-600">{item.symptom}</p>
              <div className="mt-3 flex items-center justify-between pl-11 text-[10px] text-slate-400">
                <span>{item.device_model || "Chưa xác định thiết bị"}</span>
                <span>
                  {item.steps.filter((step) => step.status === "done").length}/{item.steps.length} bước
                </span>
              </div>
            </button>
          ))
        ) : (
          <EmptyState art="inbox" title="Chưa có ca sửa" className="px-6 py-12">
            Tạo ca đầu tiên từ thông tin bàn giao.
          </EmptyState>
        )}
      </div>
    </section>
  );
}
