"use client";
import { AlertCircle, WifiOff } from "lucide-react";
import type { QueuedAction } from "@/lib/offlineQueue";

type Props = {
  snapshotAt: string | null;
  error: string;
  online: boolean;
  queued: QueuedAction[];
  notice: string;
  legacyCount: number;
  rejectedActions: QueuedAction[];
  onReview: (action: QueuedAction, retry: boolean) => void;
};

/** Các dòng báo đầu màn ca: bản lưu offline, lỗi, hàng đợi khi mất sóng, thao tác bị từ chối. */
export default function FieldSyncNotices({
  snapshotAt,
  error,
  online,
  queued,
  notice,
  legacyCount,
  rejectedActions,
  onReview,
}: Props) {
  return (
    <>
      {snapshotAt && (
        <div className="flex items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <WifiOff className="h-4 w-4" /> Đang xem bản lưu offline lúc {new Date(snapshotAt).toLocaleString("vi-VN")}.
          Thay đổi sẽ được xếp hàng và gửi khi có mạng.
        </div>
      )}
      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> {error}
        </div>
      )}

      {(!online || queued.length > 0 || notice) && (
        <div
          role="status"
          className={`sticky top-0 z-20 flex items-start gap-2 rounded-xl border px-4 py-3 text-sm shadow-xs backdrop-blur-sm ${
            !online || queued.length > 0
              ? "border-amber-300 bg-amber-50/95 text-amber-900"
              : "border-emerald-300 bg-emerald-50/95 text-emerald-900"
          }`}
        >
          <WifiOff className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="flex-1">
            <p className="font-semibold">
              {!online ? "Đang mất kết nối" : queued.length > 0 ? "Còn thao tác chờ gửi" : "Đã đồng bộ"}
            </p>
            <p className="mt-0.5 text-[13px] leading-5">
              {notice ||
                (queued.length > 0
                  ? `${queued.length} thao tác đang chờ: ${queued.map((q) => q.label).join(" · ")}`
                  : "Thao tác vẫn ghi được; máy sẽ tự gửi lên khi có sóng trở lại.")}
            </p>
          </div>
        </div>
      )}

      {legacyCount > 0 && (
        <p role="alert" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          Có {legacyCount} thao tác từ phiên bản cũ chưa xác định được tài khoản gốc. Dữ liệu vẫn được giữ trên máy; cần
          đối chiếu trước khi gửi lại.
        </p>
      )}
      {rejectedActions.length > 0 && (
        <section
          aria-label="Thao tác cần xem lại"
          className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900"
        >
          <p className="font-semibold">{rejectedActions.length} thao tác chưa được máy chủ chấp nhận</p>
          {rejectedActions.map((action) => (
            <div key={action.id} className="mt-3 border-t border-rose-200 pt-3">
              <p className="font-medium">{action.label}</p>
              <p className="mt-1 whitespace-pre-wrap">
                {typeof action.body.detail === "string" ? action.body.detail : JSON.stringify(action.body)}
              </p>
              <p className="mt-1">{action.error}</p>
              <div className="mt-2 flex gap-4">
                <button type="button" className="font-semibold underline" onClick={() => onReview(action, true)}>
                  Thử lại
                </button>
                <button type="button" className="underline" onClick={() => onReview(action, false)}>
                  Bỏ thao tác
                </button>
              </div>
            </div>
          ))}
        </section>
      )}
    </>
  );
}
