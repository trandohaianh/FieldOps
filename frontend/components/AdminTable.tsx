"use client";

import { Activity, FileText, MessagesSquare, Trash2, Users } from "lucide-react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { EmptyState, StatCard } from "@/components/lively";

export type AdminUser = {
  id: number;
  email: string;
  role: string;
  created_at: string;
  doc_count: number;
  message_count: number;
};

export type AdminStats = {
  total_users: number;
  total_docs: number;
  total_messages: number;
  queries_today: number;
};

export function StatsCards({ stats, dailyLimit }: { stats: AdminStats; dailyLimit?: number }) {
  const today = stats.queries_today;
  const nearLimit = dailyLimit ? today / dailyLimit >= 0.9 : false;
  const cards = [
    { label: "Tổng users", value: stats.total_users, icon: Users, tone: "brand" as const },
    { label: "Tổng tài liệu", value: stats.total_docs, icon: FileText, tone: "brand-2" as const },
    { label: "Tổng tin nhắn", value: stats.total_messages, icon: MessagesSquare, tone: "brand-3" as const },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
      {cards.map((c, i) => (
        <StatCard key={c.label} index={i} label={c.label} value={c.value} icon={c.icon} tone={c.tone} />
      ))}
      <StatCard
        index={3}
        label="Truy vấn hôm nay"
        value={today}
        icon={Activity}
        tone={nearLimit ? "attention" : "brand"}
        progress={dailyLimit ? today / dailyLimit : undefined}
        progressLabel="Truy vấn hôm nay so với hạn mức"
        hint={dailyLimit ? `Hạn mức ${dailyLimit}/ngày` : undefined}
      />
    </div>
  );
}

export function UsersTable({ users, onRefresh }: { users: AdminUser[]; onRefresh: () => void }) {
  async function del(id: number, email: string) {
    if (!confirm(`Xóa user ${email} và toàn bộ dữ liệu?`)) return;
    await api.delete(`/admin/users/${id}`);
    onRefresh();
  }

  return (
    <div className="border rounded-lg overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-muted/50">
          <tr>
            <th className="text-left p-3">Email</th>
            <th className="text-left p-3">Role</th>
            <th className="text-left p-3">Docs</th>
            <th className="text-left p-3">Messages</th>
            <th className="text-left p-3">Ngày tạo</th>
            <th className="p-3" />
          </tr>
        </thead>
        <tbody>
          {users.length === 0 && (
            <tr>
              <td colSpan={6} className="p-4 text-center text-muted-foreground">
                <EmptyState art="inbox" compact>
                  Không có dữ liệu người dùng
                </EmptyState>
              </td>
            </tr>
          )}
          {users.map((u) => (
            <tr key={u.id} className="border-t">
              <td className="p-3">{u.email}</td>
              <td className="p-3">
                <Badge variant={u.role === "admin" ? "default" : "secondary"}>{u.role}</Badge>
              </td>
              <td className="p-3">{u.doc_count}</td>
              <td className="p-3">{u.message_count}</td>
              <td className="p-3 text-muted-foreground">{u.created_at ? String(u.created_at).slice(0, 10) : "—"}</td>
              <td className="p-3 text-right">
                <Button variant="ghost" size="icon" onClick={() => del(u.id, u.email)}>
                  <Trash2 className="h-4 w-4 text-destructive" />
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
