// Tên mục đang mở, hiện ở thanh trên. Chọn đường dẫn KHỚP DÀI NHẤT (và chỉ khớp trọn từng đoạn
// "/…"), nên /field/schedule là "Điều phối tuyến" chứ không bị nhận nhầm là "Ca hiện trường".
const SECTIONS: { href: string; label: string }[] = [
  { href: "/field", label: "Ca hiện trường" },
  { href: "/field/schedule", label: "Điều phối tuyến" },
  { href: "/field/integrations", label: "Kết nối CRM/NMS" },
  { href: "/chat", label: "Trợ lý tài liệu" },
  { href: "/docs", label: "Tài liệu cá nhân" },
  { href: "/analytics", label: "Thống kê" },
  { href: "/settings", label: "Cài đặt" },
  { href: "/admin/costs", label: "Chi phí AI & hạ tầng" },
  { href: "/admin", label: "Quản trị" },
];

export function sectionLabel(pathname: string): string {
  let best: { href: string; label: string } | undefined;
  for (const s of SECTIONS) {
    const matches = pathname === s.href || pathname.startsWith(s.href + "/");
    if (matches && (!best || s.href.length > best.href.length)) best = s;
  }
  return best?.label ?? "";
}
