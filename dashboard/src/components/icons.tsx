import type { ComponentType } from "react";
import {
  Activity as LucideActivity,
  AppWindow as LucideAppWindow,
  ArrowDown as LucideArrowDown,
  ArrowRight as LucideArrowRight,
  ArrowUpLeft as LucideArrowUpLeft,
  Check as LucideCheck,
  CodeXml as LucideCodeXml,
  CornerDownLeft as LucideCornerDownLeft,
  Gamepad2 as LucideGamepad2,
  Image as LucideImage,
  MessagesSquare as LucideMessagesSquare,
  Palette as LucidePalette,
  Play as LucidePlay,
  Users as LucideUsers,
  BookMarked as LucideBookMarked,
  BookOpenText as LucideBookOpenText,
  BriefcaseBusiness as LucideBriefcaseBusiness,
  Building2 as LucideBuilding2,
  ChartColumn as LucideChartColumn,
  ChartScatter as LucideChartScatter,
  Clock3 as LucideClock3,
  CircleCheck as LucideCircleCheck,
  CircleHelp as LucideCircleHelp,
  CircleMinus as LucideCircleMinus,
  CircleX as LucideCircleX,
  ClipboardList as LucideClipboardList,
  Copy as LucideCopy,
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
  FilePenLine as LucideFilePenLine,
  Filter as LucideFilter,
  FlaskConical as LucideFlaskConical,
  FolderKanban as LucideFolderKanban,
  Gauge as LucideGauge,
  GitBranch as LucideGitBranch,
  Gavel as LucideGavel,
  LayoutDashboard as LucideLayoutDashboard,
  Library as LucideLibrary,
  Layers as LucideLayers,
  ListTree as LucideListTree,
  ListChecks as LucideListChecks,
  MinusCircle as LucideMinusCircle,
  Moon as LucideMoon,
  NotebookText as LucideNotebookText,
  ReceiptText as LucideReceiptText,
  Stamp as LucideStamp,
  TriangleAlert as LucideTriangleAlert,
  Scale as LucideScale,
  Search as LucideSearch,
  Settings as LucideSettings,
  ShieldCheck as LucideShieldCheck,
  SlidersHorizontal as LucideSlidersHorizontal,
  Sparkles as LucideSparkles,
  Sun as LucideSun,
  UserCheck as LucideUserCheck,
  UserRound as LucideUserRound,
  Wallet as LucideWallet,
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
export const ArrowDown = withDefaults(LucideArrowDown);
export const ArrowRight = withDefaults(LucideArrowRight);
export const ArrowUpLeft = withDefaults(LucideArrowUpLeft);
export const Check = withDefaults(LucideCheck);
export const CodeXml = withDefaults(LucideCodeXml);
export const CornerDownLeft = withDefaults(LucideCornerDownLeft);
export const Gamepad2 = withDefaults(LucideGamepad2);
export const ImageIcon = withDefaults(LucideImage);
export const MessagesSquare = withDefaults(LucideMessagesSquare);
export const Palette = withDefaults(LucidePalette);
export const Play = withDefaults(LucidePlay);
export const AppWindow = withDefaults(LucideAppWindow);
export const Users = withDefaults(LucideUsers);
export const BookMarked = withDefaults(LucideBookMarked);
export const BookOpenText = withDefaults(LucideBookOpenText);
export const BriefcaseBusiness = withDefaults(LucideBriefcaseBusiness);
export const Building2 = withDefaults(LucideBuilding2);
export const ChartColumn = withDefaults(LucideChartColumn);
export const ChartScatter = withDefaults(LucideChartScatter);
export const Clock3 = withDefaults(LucideClock3);
export const CircleCheck = withDefaults(LucideCircleCheck);
export const CircleHelp = withDefaults(LucideCircleHelp);
export const CircleMinus = withDefaults(LucideCircleMinus);
export const CircleX = withDefaults(LucideCircleX);
export const ClipboardList = withDefaults(LucideClipboardList);
export const Copy = withDefaults(LucideCopy);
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
export const FilePenLine = withDefaults(LucideFilePenLine);
export const Filter = withDefaults(LucideFilter);
export const FlaskConical = withDefaults(LucideFlaskConical);
export const FolderKanban = withDefaults(LucideFolderKanban);
export const Gauge = withDefaults(LucideGauge);
export const GitBranch = withDefaults(LucideGitBranch);
export const Gavel = withDefaults(LucideGavel);
export const LayoutDashboard = withDefaults(LucideLayoutDashboard);
export const Library = withDefaults(LucideLibrary);
export const Layers = withDefaults(LucideLayers);
export const ListTree = withDefaults(LucideListTree);
export const ListChecks = withDefaults(LucideListChecks);
export const MinusCircle = withDefaults(LucideMinusCircle);
export const Moon = withDefaults(LucideMoon);
export const NotebookText = withDefaults(LucideNotebookText);
export const ReceiptText = withDefaults(LucideReceiptText);
export const Stamp = withDefaults(LucideStamp);
export const TriangleAlert = withDefaults(LucideTriangleAlert);
export const Scale = withDefaults(LucideScale);
export const Search = withDefaults(LucideSearch);
export const Settings = withDefaults(LucideSettings);
export const ShieldCheck = withDefaults(LucideShieldCheck);
export const SlidersHorizontal = withDefaults(LucideSlidersHorizontal);
export const Sparkles = withDefaults(LucideSparkles);
export const Sun = withDefaults(LucideSun);
export const UserCheck = withDefaults(LucideUserCheck);
export const UserRound = withDefaults(LucideUserRound);
export const Wallet = withDefaults(LucideWallet);
export const Wrench = withDefaults(LucideWrench);
export const X = withDefaults(LucideX);
export const XCircle = withDefaults(LucideXCircle);
