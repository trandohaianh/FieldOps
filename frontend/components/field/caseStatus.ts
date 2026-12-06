import type { FieldStatus } from "@/lib/api";

/** Nhãn trạng thái ca hiển thị cho người dùng (danh sách ca và chọn trạng thái ở chi tiết ca). */
export const STATUS_LABEL: Record<FieldStatus, string> = {
  open: "Mới tiếp nhận",
  in_progress: "Đang xử lý",
  waiting: "Chờ khách hàng",
  escalated: "Chuyển cấp",
  resolved: "Đã hoàn tất",
};

export const STATUS_STYLE: Record<FieldStatus, string> = {
  open: "bg-blue-50 text-blue-700",
  in_progress: "bg-indigo-50 text-indigo-700",
  waiting: "bg-amber-50 text-amber-700",
  escalated: "bg-rose-50 text-rose-700",
  resolved: "bg-emerald-50 text-emerald-700",
};
