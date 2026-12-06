"use client";
import { Plus, Wrench } from "lucide-react";
import type { FieldWorkspace } from "@/lib/api";

type Props = {
  workspaces: FieldWorkspace[];
  workspaceId: number | null;
  onSelectWorkspace: (id: number) => void;
  onCreateWorkspace: () => void;
  onOpenForm: () => void;
};

/** Đầu màn ca: tiêu đề, chọn đội, tạo đội, mở phiếu ca mới. */
export default function FieldPageHeader({
  workspaces,
  workspaceId,
  onSelectWorkspace,
  onCreateWorkspace,
  onOpenForm,
}: Props) {
  return (
    <header className="fo-fade-up flex flex-wrap items-center justify-between gap-4">
      <div>
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-[0.16em] text-indigo-600">
          <Wrench className="h-4 w-4" /> Hiện trường
        </div>
        <h1 className="fo-title-accent mt-2 text-2xl font-bold tracking-tight text-slate-900 md:text-3xl">
          Ca sửa hiện trường
        </h1>
        <p className="mt-1 max-w-2xl text-sm text-slate-500">
          Tiếp nhận ca tổng đài đã bàn giao, tra quy trình đúng model thiết bị và ghi nhận kết quả xử lý.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <select
          value={workspaceId ?? ""}
          onChange={(event) => onSelectWorkspace(Number(event.target.value))}
          className="h-10 w-full min-w-0 shrink-0 rounded-lg border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 sm:w-auto sm:max-w-[220px]"
        >
          {workspaces.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={onCreateWorkspace}
          className="flex h-10 shrink-0 items-center gap-2 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
        >
          <Plus className="h-4 w-4" /> Tạo đội
        </button>
        <button
          type="button"
          onClick={onOpenForm}
          className="flex h-10 shrink-0 items-center gap-2 whitespace-nowrap rounded-lg bg-indigo-600 px-4 text-sm font-semibold text-white shadow-xs hover:bg-indigo-700"
        >
          <Plus className="h-4 w-4" /> Tạo ca sửa
        </button>
      </div>
    </header>
  );
}
