"use client";
import type { FormEvent } from "react";
import { Activity, CircleUserRound, Users } from "lucide-react";
import { fadeUp } from "@/components/lively";
import type { FieldMember } from "@/lib/api";

type Props = {
  members: FieldMember[];
  isOwner: boolean;
  memberEmail: string;
  onMemberEmailChange: (value: string) => void;
  onAddMember: (event: FormEvent<HTMLFormElement>) => void;
};

/** Thành viên đội kỹ thuật; trưởng đội thêm người bằng email tài khoản đã đăng ký. */
export default function TeamPanel({ members, isOwner, memberEmail, onMemberEmailChange, onAddMember }: Props) {
  return (
    <section
      className={`${fadeUp(5).className} rounded-2xl border border-slate-200 bg-white p-5 shadow-xs`}
      style={fadeUp(5).style}
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Users className="h-4 w-4 text-indigo-600" /> Đội kỹ thuật
          </h2>
          <p className="mt-1 text-xs text-slate-500">{members.length} thành viên trong đội</p>
        </div>
        <Activity className="h-4 w-4 text-slate-300" />
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {members.map((member) => (
          <span
            key={member.user_id}
            className="inline-flex items-center gap-1.5 rounded-full bg-slate-50 px-3 py-1.5 text-[11px] text-slate-700"
          >
            <CircleUserRound className="h-3.5 w-3.5 text-indigo-500" /> {member.email}{" "}
            <span className="text-slate-400">{member.role}</span>
          </span>
        ))}
      </div>
      {isOwner && (
        <form onSubmit={onAddMember} className="mt-4 flex gap-2 border-t border-slate-100 pt-4">
          <input
            type="email"
            required
            value={memberEmail}
            onChange={(event) => onMemberEmailChange(event.target.value)}
            className="min-w-0 flex-1 rounded-lg border border-slate-200 px-3 py-2 text-xs"
            placeholder="Email tài khoản đã đăng ký"
          />
          <button className="rounded-lg bg-slate-900 px-3 text-xs font-semibold text-white">Thêm thành viên</button>
        </form>
      )}
    </section>
  );
}
