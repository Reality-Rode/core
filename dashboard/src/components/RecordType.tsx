import {
  Activity, ArrowRightLeft, BookMarked, BookOpen, Bot, BriefcaseBusiness, Building2, ChartColumn, ClipboardList,
  Cog, Cpu, FilePenLine, FileText, FlaskConical, Gavel, GitBranch, Layers, ListChecks, ListTree, NotebookText,
  ReceiptText, Stamp, UserRound, Wallet, Wrench, type IconComponent,
} from "@/components/icons";
import { cn } from "@/lib/cn";
import { kindSpec, type RecordKind, type TypeFamily } from "@/lib/visualKinds";

const icons: Record<string, IconComponent> = {
  UserRound, Bot, Gavel, NotebookText, BookOpen, GitBranch, Activity, ArrowRightLeft, ListTree, FilePenLine,
  ClipboardList, ListChecks, FlaskConical, BookMarked, BriefcaseBusiness, Stamp, Wallet, ReceiptText, ChartColumn,
  Cog, Cpu, Wrench, FileText, Building2, Layers,
};

export function typeClass(kind: string): string {
  const family: TypeFamily = Object.hasOwn(kindSpec, kind)
    ? (kindSpec as Record<string, { family: TypeFamily }>)[kind].family
    : "graphite";
  return `rr-type rr-type-${family}`;
}

export function RecordType({ kind, compact = false }: { kind: string; compact?: boolean }) {
  const spec = Object.hasOwn(kindSpec, kind)
    ? (kindSpec as Record<string, { label: string; icon: string; family: TypeFamily }>)[kind]
    : kindSpec.other;
  const Icon = icons[spec.icon] ?? FileText;
  return (
    <span className={cn("rr-record-type", typeClass(kind), compact && "rr-record-type-compact")}>
      <span className="rr-record-type-icon" aria-hidden="true"><Icon size={compact ? 16 : 20} /></span>
      <span>{spec.label}</span>
    </span>
  );
}
