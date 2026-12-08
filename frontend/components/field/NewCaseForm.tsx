"use client";
import type { FormEvent } from "react";

export type NewCaseFormValues = {
  title: string;
  symptom: string;
  customer_label: string;
  address: string;
  device_model: string;
};

export const EMPTY_CASE_FORM: NewCaseFormValues = {
  title: "",
  symptom: "",
  customer_label: "",
  address: "",
  device_model: "",
};

type Props = {
  form: NewCaseFormValues;
  onChange: (form: NewCaseFormValues) => void;
  busy: boolean;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onClose: () => void;
};

/** Phiếu ca sửa mới. Bản nháp nằm ở trang (đóng rồi mở lại vẫn còn chữ đang gõ). */
export default function NewCaseForm({ form, onChange, busy, onSubmit, onClose }: Props) {
  return (
    <form onSubmit={onSubmit} className="fo-fade-up rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
      <div className="mb-4 flex items-center justify-between">
        <div>
          <h2 className="font-semibold text-slate-900">Phiếu ca sửa mới</h2>
          <p className="mt-1 text-xs text-slate-500">Ghi lại triệu chứng và những gì tổng đài đã kiểm tra.</p>
        </div>
        <button type="button" onClick={onClose} className="text-sm text-slate-500">
          Đóng
        </button>
      </div>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        <Input
          label="Tiêu đề *"
          value={form.title}
          onChange={(value) => onChange({ ...form, title: value })}
          placeholder="Mất kết nối Internet"
          required
        />
        <Input
          label="Khách hàng"
          value={form.customer_label}
          onChange={(value) => onChange({ ...form, customer_label: value })}
          placeholder="Mã/nhãn khách hàng"
        />
        <Input
          label="Model thiết bị"
          value={form.device_model}
          onChange={(value) => onChange({ ...form, device_model: value })}
          placeholder="ONT / modem"
        />
        <Input
          label="Địa chỉ"
          value={form.address}
          onChange={(value) => onChange({ ...form, address: value })}
          placeholder="Địa chỉ xử lý"
        />
        <label className="text-xs font-semibold text-slate-600 md:col-span-2 xl:col-span-2">
          Triệu chứng và thông tin tổng đài bàn giao *
          <textarea
            required
            value={form.symptom}
            onChange={(event) => onChange({ ...form, symptom: event.target.value })}
            className="mt-1.5 min-h-20 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm font-normal outline-hidden focus:border-indigo-400"
            placeholder="Triệu chứng, bước đã thử, kết quả đo..."
          />
        </label>
      </div>
      <button
        disabled={busy}
        className="mt-4 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
      >
        {busy ? "Đang tạo..." : "Tạo ca"}
      </button>
    </form>
  );
}

function Input({
  label,
  value,
  onChange,
  placeholder,
  required,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  required?: boolean;
}) {
  return (
    <label className="text-xs font-semibold text-slate-600">
      {label}
      <input
        required={required}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="mt-1.5 h-10 w-full rounded-lg border border-slate-200 px-3 text-sm font-normal outline-hidden focus:border-indigo-400"
        placeholder={placeholder}
      />
    </label>
  );
}
