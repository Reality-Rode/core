import type { ComponentType } from "react";
import {
  Activity as LucideActivity,
  AlertTriangle as LucideAlertTriangle,
  ArrowRightLeft as LucideArrowRightLeft,
  BookOpen as LucideBookOpen,
  Bot as LucideBot,
  Boxes as LucideBoxes,
  CheckCircle2 as LucideCheckCircle2,
  ChevronDown as LucideChevronDown,
  ChevronLeft as LucideChevronLeft,
  ChevronRight as LucideChevronRight,
  Circle as LucideCircle,
  CircleDot as LucideCircleDot,
  ClipboardCheck as LucideClipboardCheck,
  Clock as LucideClock,
  Cog as LucideCog,
  Cpu as LucideCpu,
  Crosshair as LucideCrosshair,
  ExternalLink as LucideExternalLink,
  EyeOff as LucideEyeOff,
  FileText as LucideFileText,
  Filter as LucideFilter,
  FlaskConical as LucideFlaskConical,
  Gauge as LucideGauge,
  GitBranch as LucideGitBranch,
  Library as LucideLibrary,
  ListTree as LucideListTree,
  MinusCircle as LucideMinusCircle,
  Scale as LucideScale,
  Search as LucideSearch,
  Settings as LucideSettings,
  ShieldCheck as LucideShieldCheck,
  SlidersHorizontal as LucideSlidersHorizontal,
  Sparkles as LucideSparkles,
  UserCheck as LucideUserCheck,
  Wrench as LucideWrench,
  X as LucideX,
  XCircle as LucideXCircle,
  type LucideProps,
} from "lucide-react";

export type IconComponent = ComponentType<LucideProps>;

function withDefaults(Icon: IconComponent): IconComponent {
  return function WrappedIcon({
    size = 16,
    strokeWidth = 1.75,
    "aria-hidden": ariaHidden = true,
    ...rest
  }: LucideProps) {
    return <Icon size={size} strokeWidth={strokeWidth} aria-hidden={ariaHidden} {...rest} />;
  };
}

export const Activity = withDefaults(LucideActivity);
export const AlertTriangle = withDefaults(LucideAlertTriangle);
export const ArrowRightLeft = withDefaults(LucideArrowRightLeft);
export const BookOpen = withDefaults(LucideBookOpen);
export const Bot = withDefaults(LucideBot);
export const Boxes = withDefaults(LucideBoxes);
export const CheckCircle2 = withDefaults(LucideCheckCircle2);
export const ChevronDown = withDefaults(LucideChevronDown);
export const ChevronLeft = withDefaults(LucideChevronLeft);
export const ChevronRight = withDefaults(LucideChevronRight);
export const Circle = withDefaults(LucideCircle);
export const CircleDot = withDefaults(LucideCircleDot);
export const ClipboardCheck = withDefaults(LucideClipboardCheck);
export const Clock = withDefaults(LucideClock);
export const Cog = withDefaults(LucideCog);
export const Cpu = withDefaults(LucideCpu);
export const Crosshair = withDefaults(LucideCrosshair);
export const ExternalLink = withDefaults(LucideExternalLink);
export const EyeOff = withDefaults(LucideEyeOff);
export const FileText = withDefaults(LucideFileText);
export const Filter = withDefaults(LucideFilter);
export const FlaskConical = withDefaults(LucideFlaskConical);
export const Gauge = withDefaults(LucideGauge);
export const GitBranch = withDefaults(LucideGitBranch);
export const Library = withDefaults(LucideLibrary);
export const ListTree = withDefaults(LucideListTree);
export const MinusCircle = withDefaults(LucideMinusCircle);
export const Scale = withDefaults(LucideScale);
export const Search = withDefaults(LucideSearch);
export const Settings = withDefaults(LucideSettings);
export const ShieldCheck = withDefaults(LucideShieldCheck);
export const SlidersHorizontal = withDefaults(LucideSlidersHorizontal);
export const Sparkles = withDefaults(LucideSparkles);
export const UserCheck = withDefaults(LucideUserCheck);
export const Wrench = withDefaults(LucideWrench);
export const X = withDefaults(LucideX);
export const XCircle = withDefaults(LucideXCircle);
