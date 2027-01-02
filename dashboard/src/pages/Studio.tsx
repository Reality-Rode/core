import { OrganizationManager } from "../components/OrganizationManager";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { PolicyAssignments } from "@/components/PolicyAssignments";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  GitBranch,
  ShieldCheck,
  Sparkles,
  X,
  UserCheck,
  XCircle,
} from "@/components/icons";
import { EmptyState, ErrorBanner, Page } from "@/components/shell";
import { useAIConnections } from "@/components/AIConnections";
import { ModelPicker } from "@/components/ModelPicker";
import { isManagedProvider, providerError, resolveModel, selectionPayload, sourceLabel, type LegacyModel } from "@/lib/modelSelection";
import { ChevronDown, ChevronUp, LoaderCircle, MessagesSquare, Undo2 } from "lucide-react";
import { PackReview, type PackReviewTarget } from "@/components/PackReview";
import type { PackKind } from "@/lib/organizationPack";
import { ShadowInterview } from "@/components/ShadowInterview";
import { applyPreferences, type Preference } from "@/lib/shadowing";
import { ChipList, Drawer, StatusBadge, SubTabs } from "@/components/ui";
import { RecordType, typeClass } from "@/components/RecordType";
import { definitionName, displayName, nameFromId, proposalDefinitionName } from "@/lib/displayNames";
import { RunCheckHeader, RunCheckStatus, RunControlCard, useRunControls } from "@/components/RunControls";
import { canPromoteProposal, visibleRunControls } from "@/lib/runControls";
import { WorkflowEditor } from "@/components/WorkflowEditor";
import { OpenDocumentDrafts, OtherDrafts } from "@/components/StudioDrafts";
import {
  draftDocument, listStudioDrafts, moveStudioDraft, newDraftId, onDraftRemoved, removeStudioDraft, sameFields, saveStudioDraft, useStudioDrafts,
  type DraftFields, type PublishedDocument, type SectionEdits, type StudioDraft, type VisualDraft,
} from "@/lib/studioDrafts";
import { RoleTagEditor } from "@/components/RoleTagEditor";
import { retargetTaggedStarter, roleMatches } from "@/lib/roleTags";
import { BulkPolicyMetadataEditor, PolicyMetadataFields } from "@/components/PolicyMetadataEditor";
import { metadataDraft, metadataFromDraft } from "@/lib/policyMetadata";
import { FolderAccessPolicy } from "@/components/FolderAccessPolicy";
import { WatchdogPanel } from "@/components/WatchdogPanel";
import { Guides } from "@/components/Guides";
import { BulkProposalBar, BulkProposalDrawer, type BulkAction } from "@/components/BulkProposals";
import { approveReviewedProposal } from "@/lib/bulkProposals";
import { inOrder, orderHold } from "@/lib/proposalOrder";
import { pendingSections, WorkflowFields, WorkflowSetup, workflowSettings } from "@/components/WorkflowSetup";
import { scopedDefinitions, studioDraftDefaults, unassignedRoles } from "@/lib/studioScope";
import { deliveryChoices, type TeamMap } from "@/lib/teamMap";
import { useTeamScope } from "@/lib/teamScope";
import { workflowAssignment } from "@/lib/workflowAssignment";
import { checkedWorkflowMode, workflowModeError, workflowModes, type WorkflowMode } from "@/lib/workflowDraft";
import { validSetupId } from "@/lib/teamSetup";
import {
  addTeamWorkflow,
  editFeedbackMetadata,
  discardAuthorProposal,
  draftWithAgent,
  fetchAuthorDoc,
  getAuthorProposal,
  hasPendingDraft,
  isAuthoringAvailable,
  isPhoneView,
  listAuthorProposals,
  moveAuthorProposal,
  listDrafterProviders,
  previewAuthorProposal,
  refineWithAgent,
  resumeDraft,
  roleTagCatalog,
  stageAuthorProposal,
  stageSharedPolicyAssignment,
  type AuthoringPreviewResponse,
  type AuthoringProposal,
  type AuthoringProposalDetail,
  type DraftProposal,
  type DrafterProvider,
  type KnowledgeRow,
  type WorkflowCatalogRow,
} from "@/lib/api";

type StudioTab = "policies" | "roles" | "workflows" | "guides" | "proposals";
type ArtifactKind = "policy" | "role" | "workflow";
type AgentJob = "draft" | "resume" | "refine";
type ReadyDraft = { draft: DraftProposal; editorVersion: number; tab: StudioTab; recovered: boolean };
// One visit to one document. `clean` is the editor as opened, before any edit.
type EditSession = { id: string; documentId: string | null; published: PublishedDocument | null; clean: DraftFields };
const emptyKnowledge: KnowledgeRow[] = [];
const emptyWorkflows: WorkflowCatalogRow[] = [];
const mockProvider: DrafterProvider = {
  id: "mock",
  label: "Mock",
  adapter: "mock",
  available: true,
  is_default: true,
};

function newDocumentFields(kind: ArtifactKind, targetId: string, summary = ""): DraftFields {
  return { targetId, newWorkflow: kind === "workflow", workflowIdLocked: false, attachRoles: "", summary, evalYaml: "", sections: {} };
}

function startSession(clean: DraftFields, documentId: string | null = null, published: PublishedDocument | null = null): EditSession {
  return { id: newDraftId(), documentId, published, clean };
}

function proposalTitle(proposal: AuthoringProposal) {
  return proposal.feedback_scope ? proposal.summary : displayName({ kind: "proposal", title: proposal.summary, id: proposal.id });
}

function jobError(message: string, subject: string): string | undefined {
  switch (message) {
    case "REFUSE_JOB_EXPIRED":
      return `The saved ${subject} expired. Submit the request again to start over.`;
    case "REFUSE_JOB_OFFLINE":
      return `Studio lost contact with the ${subject} job. Check the local connection, then try again.`;
    case "REFUSE_BACKEND_BUSY":
      return "The local Studio worker is busy. Try again when the current request finishes.";
  }
}

function JobStatus({ children }: { children: string }) {
  return (
    <p role="status" className="flex items-center gap-2 text-sm text-secondary">
      <LoaderCircle size={16} aria-hidden="true" className="motion-safe:animate-spin" />
      {children}
    </p>
  );
}

function starterTemplate(kind: ArtifactKind, id: string, defaults: ReturnType<typeof studioDraftDefaults>, mode?: WorkflowMode): string {
  const today = new Date().toISOString().slice(0, 10);
  if (kind === "role") {
    return [
      "---",
      `id: ${id}`,
      "type: role",
      `title: ${JSON.stringify(nameFromId("role", id) ?? "")}`,
      "source: studio",
      "owner: team",
      "confidence: 0.9",
      `effective_from: ${today}`,
      "tags: [custom]",
      `required_ids: ${JSON.stringify(defaults.requiredIds)}`,
      "allowed_tags: [custom]",
      "forbidden: [edit-prod-secrets]",
      `output_contract: Verified output for ${id}`,
      "---",
      "",
      `Role definition for ${id}.`,
      "",
    ].join("\n");
  }
  if (kind === "workflow") {
    if (!mode) return "";
    return [
      "---",
      `id: ${JSON.stringify(id.trim())}`,
      "type: workflow",
      "source: studio",
      "owner: team",
      "confidence: 0.9",
      `effective_from: ${today}`,
      "tags: [workflow]",
      ...(mode === "session" ? ["steps: []"] : [
        "schema_version: 2",
        defaults.steps.length ? "steps:" : "steps: []",
        ...defaults.steps.flatMap(({ step, role, contract }) => [
          `- step_id: ${step}`,
          `  role_id: ${role}`,
          `  required_policy_ids: ${JSON.stringify(defaults.workflowPolicyIds)}`,
          "  exclusive_paths: []",
          `  output_contract: ${JSON.stringify(contract)}`,
          "  required_checks: [artifact-nonempty]",
          "  attempt_limit: 3",
        ]),
        workflowSettings.communication,
        workflowSettings.budgets,
        "completion:",
        "  hook_id: none",
        "  require_all_steps_accepted: true",
      ]),
      "---",
      "",
      `Workflow definition for ${id}.`,
      "",
    ].join("\n");
  }
  return [
    "---",
    `id: ${id}`,
    "type: policy",
    `title: ${JSON.stringify(nameFromId("policy", id) ?? "")}`,
    "source: studio",
    "owner: security-team",
    "confidence: 0.95",
    `effective_from: ${today}`,
    "tags: [security]",
    "---",
    "",
    `Policy requirements for ${id}.`,
    "",
  ].join("\n");
}

interface RoleOption {
  id: string;
  title?: string;
}

function RoleMultiSelect({
  value,
  onChange,
  availableRoles,
  scoped,
}: {
  value: string[];
  onChange: (next: string[]) => void;
  availableRoles: RoleOption[];
  scoped: boolean;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);

  const selectedSet = useMemo(() => new Set(value), [value]);
  const suggestions = useMemo(() => {
    const q = query.trim().toLowerCase();
    return availableRoles.filter((r) => {
      if (selectedSet.has(r.id)) return false;
      if (!q) return true;
      return r.id.toLowerCase().includes(q) || (r.title || "").toLowerCase().includes(q);
    });
  }, [availableRoles, selectedSet, query]);

  const addRoles = (ids: string[]) => {
    const cleaned = ids.map((id) => id.trim()).filter((id) =>
      id && (!scoped || availableRoles.some((role) => role.id === id)));
    if (cleaned.length === 0) return;
    const next = [...value];
    for (const id of cleaned) {
      if (!next.includes(id)) next.push(id);
    }
    onChange(next);
    setQuery("");
    setActiveIdx(0);
  };

  const removeRole = (id: string) => {
    onChange(value.filter((v) => v !== id));
  };

  return (
    <div className="relative flex flex-col gap-1 text-xs">
      <span className="font-medium text-secondary">Attach to additional roles</span>
      <div className="flex flex-wrap items-center gap-1.5 rounded-control border border-border bg-page px-2 py-1.5 focus-within:border-accent">
        {value.map((roleId) => (
          <span
            key={roleId}
            className="inline-flex items-center gap-1 rounded-pill border border-border bg-surface-subtle px-2 py-0.5 font-mono text-[11px] text-ink"
          >
            {roleId}
            <button
              type="button"
              onClick={() => removeRole(roleId)}
              aria-label={`Remove ${roleId}`}
              className="text-muted hover:text-ink"
            >
              <X size={11} />
            </button>
          </span>
        ))}
        <input
          type="text"
          aria-label="Find roles to attach"
          value={query}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onChange={(e) => {
            const raw = e.target.value;
            if (raw.includes(",")) {
              const parts = raw.split(",");
              const tail = parts.pop() ?? "";
              addRoles(parts);
              setQuery(tail);
            } else {
              setQuery(raw);
            }
            setOpen(true);
            setActiveIdx(0);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              if (suggestions.length > 0) {
                e.preventDefault();
                setOpen(true);
                setActiveIdx((i) => (i + 1) % suggestions.length);
              }
            } else if (e.key === "ArrowUp") {
              if (suggestions.length > 0) {
                e.preventDefault();
                setOpen(true);
                setActiveIdx((i) => (i - 1 + suggestions.length) % suggestions.length);
              }
            } else if (e.key === "Enter" || e.key === "Tab") {
              if (open && suggestions.length > 0 && (e.key === "Enter" || query.trim().length > 0)) {
                e.preventDefault();
                const pick = suggestions[Math.min(activeIdx, suggestions.length - 1)];
                if (pick) addRoles([pick.id]);
              } else if (e.key === "Enter" && query.trim()) {
                e.preventDefault();
                addRoles([query.trim()]);
              }
            } else if (e.key === "Escape") {
              setOpen(false);
            } else if (e.key === "Backspace" && !query && value.length > 0) {
              removeRole(value[value.length - 1]);
            }
          }}
          disabled={scoped && availableRoles.length === 0}
          placeholder={availableRoles.length === 0 ? "No roles available" : value.length === 0 ? "Type to search roles…" : "Add another role…"}
          className="min-w-[180px] flex-1 bg-transparent py-0.5 font-mono text-xs text-ink outline-none placeholder:text-muted"
        />
      </div>
      {open && suggestions.length > 0 ? (
        <ul
          role="listbox"
          className="absolute top-full right-0 left-0 z-20 mt-1 max-h-48 overflow-y-auto rounded-control border border-border bg-surface shadow-md"
        >
          {suggestions.map((role, idx) => (
            <li key={role.id} role="option" aria-selected={idx === activeIdx}>
              <button
                type="button"
                onMouseDown={(e) => {
                  e.preventDefault();
                  addRoles([role.id]);
                }}
                onMouseEnter={() => setActiveIdx(idx)}
                className={`flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-left text-xs ${
                  idx === activeIdx ? "bg-surface-subtle text-ink" : "text-ink-2 hover:bg-surface-subtle"
                }`}
              >
                <span className="font-mono font-medium">{role.id}</span>
                {role.title ? <span className="truncate text-[11px] text-muted">{role.title}</span> : null}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function StudioPage() {
  // The organization segment is already URL encoded by the Studio router.
  const organization = window.location.pathname.match(/^\/o\/([^/]+)(?:\/|$)/)?.[1] || "";
  const { map, label, scopeQuery, teamId, preview } = useTeamScope();
  const canManageDocuments = !preview && (!scopeQuery || Boolean(teamId));
  const canStartRun = canManageDocuments && (!teamId || Boolean(map));
  return <OrganizationStudio key={`${organization}:${scopeQuery}`} organization={organization}
    map={map} scopeLabel={label} teamId={teamId} canStartRun={canStartRun} canManageDocuments={canManageDocuments} />;
}

function ExportPackButton({ kind, id, name = id, onOpen }: {
  kind: PackKind;
  id: string;
  name?: string;
  onOpen: (target: PackReviewTarget) => void;
}) {
  return <button type="button" aria-label={`Export pack for ${name}`}
    className="rr-focus rounded border border-border px-2 py-0.5 text-[11px] hover:bg-page"
    onClick={() => onOpen({ action: "export", kind, id })}>
    Export pack
  </button>;
}

function OrganizationStudio({ organization, map, scopeLabel, teamId, canStartRun, canManageDocuments }: {
  organization: string; map?: TeamMap; scopeLabel: string; teamId?: string; canStartRun: boolean; canManageDocuments: boolean;
}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const mounted = useRef(false);
  const agentJob = useRef<{ kind: AgentJob; controller: AbortController } | null>(null);
  const editorVersion = useRef(0);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      agentJob.current?.controller.abort();
      agentJob.current = null;
    };
  }, []);
  const rawTab = searchParams.get("tab") as StudioTab | null;
  const activeTab: StudioTab =
    rawTab && ["policies", "roles", "workflows", "guides", "proposals"].includes(rawTab)
      ? rawTab
      : "policies";
  const initialTab = useRef(activeTab);

  const setTab = useCallback((id: string, replace = false) => {
    if (!mounted.current) return;
    setSearchParams((current) => {
      const next = new URLSearchParams(current);
      next.set("tab", id);
      next.delete("edit");
      if (id !== "proposals") next.delete("proposal");
      return next;
    }, { replace });
  }, [setSearchParams]);

  // Otherwise the shield would open again each time this tab is shown.
  const forgetWatchdogLink = useCallback(() => setSearchParams(current => {
    const next = new URLSearchParams(current);
    next.delete("watchdog");
    return next;
  }, { replace: true }), [setSearchParams]);

  const { organizationId, organizationName, snapshot, groups: installedTeams } = useTeamScope();
  const { catalog, catalogError, refreshCatalog } = snapshot;
  const knowledge = catalog?.knowledge ?? emptyKnowledge;
  const catalogWorkflows = catalog?.workflow.workflows ?? emptyWorkflows;
  const organizationMap = catalog?.workflow.team_maps?.current;
  const activeRoles = organizationMap?.roles;
  const policyCards = new Map(organizationMap?.policies.map(policy => [policy.id, policy]));
  const proposalRecordName = (kind: ArtifactKind, id: string) => proposalDefinitionName(kind, id,
    kind === "role" ? activeRoles?.find(role => role.id === id)?.name :
      kind === "policy" ? policyCards.get(id)?.name : undefined);
  const groups = catalog?.workflow.teams;
  const assignableTeams = catalog?.workflow.workflow_assignment_team_ids ?? [];
  const availableToAssign = useMemo(() => activeRoles && groups ? unassignedRoles(activeRoles, groups) : [], [activeRoles, groups]);
  const catalogReady = Boolean(catalog?.knowledge);
  const policies = useMemo(() => scopedDefinitions(knowledge.filter((row) => row.type === "policy"), map?.policies), [knowledge, map]);
  const roles = useMemo(() => scopedDefinitions(knowledge.filter((row) => row.type === "role"), map?.roles), [knowledge, map]);
  const preferred = searchParams.get("edit") ?? catalog?.workflow.default_workflow;
  const workflows = useMemo(() => deliveryChoices(scopedDefinitions(catalogWorkflows, map?.workflows), preferred),
    [catalogWorkflows, map, preferred]);
  const [proposals, setProposals] = useState<AuthoringProposal[] | null>(null);
  // A first workflow can use a role that is still a proposal. Teams list only live roles.
  const usableRoles = useMemo(() => scopedDefinitions(roles, activeRoles), [roles, activeRoles]);
  const proposedRoles = useMemo(() => map || usableRoles.length ? [] : (proposals ?? [])
    .filter(row => row.status === "staged" && row.kind === "role" && !roles.some(role => role.id === row.target_id))
    .map(row => ({ id: row.target_id })), [map, usableRoles, roles, proposals]);
  const defaults = useMemo(() => studioDraftDefaults([...usableRoles, ...proposedRoles], policies, map),
    [usableRoles, proposedRoles, policies, map]);
  const [proposalsError, setProposalsError] = useState<string | null>(null);
  const [configuredProviders, setConfiguredProviders] = useState<DrafterProvider[]>([]);
  const [providersError, setProvidersError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [bulkMetadata, setBulkMetadata] = useState(false);
  const [packReview, setPackReview] = useState<PackReviewTarget>();
  const [authoringBusy, setBusy] = useState(false);
  const [pendingJob, setPendingJob] = useState<AgentJob | null>(null);
  const [tagPending, setTagPending] = useState(false);
  const busy = authoringBusy || pendingJob !== null || tagPending;
  const [readyDraft, setReadyDraft] = useState<ReadyDraft | null>(null);
  const [resumeError, setResumeError] = useState<string | null>(null);

  const initialKind = activeTab === "roles" ? "role" : activeTab === "workflows" ? "workflow" : "policy";
  const initialId = initialKind === "role" ? "role-custom" : initialKind === "workflow" ? "" : "policy-new-rule";
  const [editorKind, setEditorKind] = useState<ArtifactKind>(initialKind);
  const [targetId, setTargetId] = useState(initialId);
  const [definitionPath, setDefinitionPath] = useState<string>();
  const [newWorkflow, setNewWorkflow] = useState(initialKind === "workflow");
  const [workflowMode, setWorkflowMode] = useState<WorkflowMode>();
  const [workflowIdLocked, setWorkflowIdLocked] = useState(false);
  const [attachRolesRaw, setAttachRolesRaw] = useState("");
  const [summary, setSummary] = useState("");
  const [draftMarkdown, setArtifactMd] = useState<string>();
  const artifactMd = draftMarkdown ?? starterTemplate(editorKind, targetId, defaults, workflowMode);
  const [shadow, setShadow] = useState<{kind: "role" | "policy"; id: string; markdown: string} | null>(null);
  const [undoShadow, setUndoShadow] = useState<{before: string; after: string} | null>(null);
  const [evalYaml, setEvalYaml] = useState("");
  const [typedSections, setWorkflowSections] = useState<SectionEdits>({});
  const workflowSections = useMemo(() => pendingSections(artifactMd, typedSections), [artifactMd, typedSections]);
  const [visualEdits, setVisualEdits] = useState<VisualDraft>();
  const [session, setSession] = useState(() => startSession(newDocumentFields(initialKind, initialId)));
  const fields = useMemo<DraftFields>(() => ({
    targetId, definitionPath, newWorkflow, workflowMode, workflowIdLocked, attachRoles: attachRolesRaw, summary,
    markdown: draftMarkdown, evalYaml, sections: workflowSections, visual: visualEdits,
  }), [targetId, definitionPath, newWorkflow, workflowMode, workflowIdLocked, attachRolesRaw, summary,
    draftMarkdown, evalYaml, workflowSections, visualEdits]);
  const edited = !sameFields(fields, session.clean);
  const chatPolicy = editorKind === "policy" && targetId.trim().startsWith("policy-feedback-");
  const [preview, setPreview] = useState<AuthoringPreviewResponse | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const previewRequest = useRef(0);

  const [visualOpen, setVisualOpen] = useState(false);
  const [checkedSource, setCheckedSource] = useState("");
  const canDraftWorkflow = defaults.steps.length > 0;
  const scopedTarget = targetId.trim();
  const workflowExists = Boolean(definitionPath) || catalogWorkflows.some(({ id }) => id === scopedTarget);
  const newWorkflowTarget = editorKind === "workflow" && (newWorkflow || !workflowExists);
  const createWorkflow = newWorkflowTarget && canManageDocuments ? true : undefined;
  const workflowTeamId = createWorkflow ? teamId : undefined;
  const workflowSource = JSON.stringify([scopedTarget, definitionPath, artifactMd, evalYaml.trim(), workflowMode, workflowTeamId, createWorkflow]);
  const workflowChecked = preview?.kind === "workflow" && checkedSource === workflowSource;
  const visibleTargets = editorKind === "workflow" ? workflows : editorKind === "role" ? roles : policies;
  const catalogTargets = editorKind === "workflow" ? catalogWorkflows : knowledge.filter((row) => row.type === editorKind);
  const targetOutsideTeam = Boolean(map && catalogTargets.some(({ id }) => id === scopedTarget) &&
    !visibleTargets.some(({ id }) => id === scopedTarget));
  const workflowIdFormatValid = /^[a-z0-9][a-z0-9-]*$/.test(scopedTarget);
  const workflowIdReserved = newWorkflowTarget && workflowIdFormatValid && !validSetupId(scopedTarget);
  const workflowIdValid = workflowIdFormatValid && !workflowIdReserved && scopedTarget.length <= 128;
  const workflowIdHelp = workflowIdLocked ? "Target ID is fixed to keep the workflow source and proposal aligned."
    : scopedTarget.length > 128 ? "Shorten the ID to 128 characters or fewer."
      : workflowIdReserved ? "That ID is a reserved Windows device name. Choose a different ID."
        : "Start with a lowercase letter or number. Use lowercase letters, numbers and hyphens, up to 128 characters.";
  const newWorkflowIdTaken = newWorkflowTarget && (workflowExists || knowledge.some(({ id }) => id === scopedTarget));
  const workflowReady = workflowIdValid && !newWorkflowIdTaken && (!newWorkflow || Boolean(workflowMode));
  const canSubmit = catalogReady && !targetOutsideTeam && (editorKind !== "workflow" || (
    canManageDocuments && canDraftWorkflow && workflowReady && Boolean(artifactMd.trim()) && (workflowMode !== "session" || draftMarkdown !== undefined)
  ));
  const editor = useRef<HTMLElement>(null);
  const authoringEnabled = isAuthoringAvailable();
  const savedDrafts = useStudioDrafts(organizationId, authoringEnabled, session.id);
  const [draftStored, setDraftStored] = useState(true);
  const teamName = groups?.find(team => team.id === teamId)?.name ?? teamId;
  const currentDraft = useCallback((from: EditSession): StudioDraft => ({
    id: from.id, organization: organizationId, kind: editorKind, documentId: from.documentId, published: from.published,
    team: teamId ? { id: teamId, name: teamName ?? teamId } : null, fields, savedAt: Date.now(),
  }), [organizationId, editorKind, teamId, teamName, fields]);
  useEffect(() => {
    if (!authoringEnabled) return;
    const draft = currentDraft(session);
    if (!edited) return removeStudioDraft(draft);
    const save = () => setDraftStored(saveStudioDraft(draft));
    save();
    return onDraftRemoved(draft, save);
  }, [authoringEnabled, currentDraft, session, edited]);
  const [failedDocument, setFailedDocument] = useState<{ kind: ArtifactKind; id: string }>();
  const documentOf = (draft: StudioDraft) => draftDocument(draft, (kind, id) =>
    (kind === "workflow" ? catalogWorkflows : knowledge.filter(row => row.type === kind)).some(row => row.id === id));
  const isOpenDocument = (draft: StudioDraft) => session.published !== null && draft.kind === editorKind &&
    session.documentId !== null && documentOf(draft) === session.documentId;
  const draftChoice = useRef<HTMLElement>(null);
  const nextFocus = useRef<typeof editor>(null);
  // Runs after every render, because the target appears only once the document and catalog are ready.
  useEffect(() => {
    if (!nextFocus.current?.current) return;
    nextFocus.current.current.focus();
    nextFocus.current = null;
  });
  const [roleQuery, setRoleQuery] = useState("");
  const [roleTagIndex, setRoleTagIndex] = useState<Map<string, string[]>>();
  const [tagLoadError, setTagLoadError] = useState(false);
  const showRoleTags = authoringEnabled && canManageDocuments && catalogReady &&
    (activeTab === "roles" || (editorKind === "role" && (activeTab === "policies" || activeTab === "workflows")));
  useEffect(() => {
    if (!showRoleTags) {
      setRoleTagIndex(undefined);
      return;
    }
    const controller = new AbortController();
    setTagLoadError(false);
    roleTagCatalog(organization, controller.signal).then(({ roles }) => {
      if (!controller.signal.aborted) setRoleTagIndex(new Map(roles.map(role => [role.id, role.tags])));
    }, () => {
      if (!controller.signal.aborted) {
        setTagLoadError(true);
        setRoleTagIndex(undefined);
      }
    });
    return () => controller.abort();
  }, [organization, showRoleTags, knowledge]);
  const tagsForRole = (role: KnowledgeRow) => showRoleTags ? roleTagIndex?.get(role.id) ?? [] : role.tags ?? [];
  const roleNames = new Map(activeRoles?.map(role => [role.id, role.name]));
  const matchingRoles = roles.filter(role => roleMatches(roleQuery, role.id, roleNames.get(role.id), tagsForRole(role)));
  const canTransferPacks = authoringEnabled && canManageDocuments && !teamId && Boolean(organization);
  const connections = useAIConnections(organization, authoringEnabled);
  const visualAvailable = authoringEnabled && canManageDocuments && catalogReady && canDraftWorkflow && editorKind === "workflow" &&
    !targetOutsideTeam && workflowReady && Boolean(artifactMd.trim());
  const managedSource = /^schema_version:[ \t]+2[ \t]*(?:#.*)?\r?$/m.test(artifactMd.split(/\r?\n---/)[0]);
  const checkedMode = workflowChecked ? checkedWorkflowMode(preview?.workflow) : undefined;
  const [draftOpen, setDraftOpen] = useState(false);
  const [draftModels, setDraftModels] = useState<Partial<Record<ArtifactKind, string>>>({});
  const [draftKind, setDraftKind] = useState<ArtifactKind>("policy");
  const [draftTargetId, setDraftTargetId] = useState("");
  const [draftPrompt, setDraftPrompt] = useState("");
  const [draftError, setDraftError] = useState<string | null>(null);
  const [draftFailed, setDraftFailed] = useState(false);

  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [selectedProposalId, setSelectedProposalId] = useState<string | null>(null);
  const [proposalDetail, setProposalDetail] = useState<AuthoringProposalDetail | null>(null);
  const [feedbackDraft, setFeedbackDraft] = useState(metadataDraft);
  const [reviewActionError, setReviewActionError] = useState<string | null>(null);
  const [reviewNotice, setReviewNotice] = useState<string | null>(null);
  const feedbackScope = proposalDetail?.proposal.feedback_scope;
  const managerScope = proposalDetail?.proposal.manager_scope;
  const policyReview = proposalDetail?.proposal.id.startsWith("policy-revision-");
  const ownerReview = Boolean(feedbackScope || managerScope || policyReview);
  const newMetadata = metadataFromDraft(feedbackDraft);
  const existingMetadata = proposalDetail?.feedback_metadata;
  const metadataDirty = Boolean(existingMetadata && (
    newMetadata.title !== existingMetadata.title ||
    newMetadata.description !== existingMetadata.description ||
    JSON.stringify(newMetadata.tags) !== JSON.stringify(existingMetadata.tags)
  ));
  const [teamChoice, setTeamChoice] = useState<string>();
  const [teamError, setTeamError] = useState<string | null>(null);
  const [confirmWeakening, setConfirmWeakening] = useState(false);
  const [refineFeedback, setRefineFeedback] = useState("");
  const [refineModel, setRefineModel] = useState<string | null>(null);
  const [refinement, setRefinement] = useState<DraftProposal | null>(null);
  const [refineError, setRefineError] = useState<string | null>(null);
  const [refineFailed, setRefineFailed] = useState(false);

  const beginAgentJob = useCallback((kind: AgentJob) => {
    if (agentJob.current) return null;
    const controller = new AbortController();
    agentJob.current = { kind, controller };
    setPendingJob(kind);
    return controller;
  }, []);

  const finishAgentJob = useCallback((controller: AbortController) => {
    if (agentJob.current?.controller !== controller) return;
    agentJob.current = null;
    setPendingJob(null);
  }, []);

  const shadowKind = editorKind === "role" && activeTab === "roles" ? "role"
    : editorKind === "policy" && activeTab === "policies" ? "policy" : null;
  const shadowAvailable = authoringEnabled && shadowKind !== null;
  const showShadow = shadow && shadowAvailable && shadow.kind === shadowKind &&
    shadow.id === targetId.trim() && shadow.markdown === artifactMd;
  const closeShadow = () => setShadow(null);
  useEffect(() => {
    if (shadow && !showShadow) setShadow(null);
  }, [shadow, showShadow]);
  const addPreferences = (preferences: Preference[]) => {
    if (!shadow || !shadowAvailable || shadow.kind !== shadowKind ||
        shadow.id !== targetId.trim() || shadow.markdown !== artifactMd || busy) {
      throw new Error("The draft changed. Close this interview and reopen it for the current draft.");
    }
    const after = applyPreferences(artifactMd, preferences);
    editorVersion.current += 1;
    setUndoShadow({before: artifactMd, after});
    setArtifactMd(after);
    setPreview(null);
    setBanner(null);
    closeShadow();
  };
  const providers = configuredProviders.filter(provider => !isManagedProvider(provider.id));
  if (!providers.some(provider => provider.id === mockProvider.id)) providers.push(mockProvider);
  const legacyModels: LegacyModel[] = providers.map(provider => ({
    id: provider.id, available: provider.available, local: provider.adapter === "mock",
    label: provider.adapter === "mock" ? "Mock · Offline sample" : provider.label,
  }));
  const draftModelsForKind = legacyModels.map(model => ({
    ...model, available: model.available && (!model.local ||
      (draftKind !== "role" || defaults.mockRoleAvailable) && (draftKind !== "workflow" || defaults.mockWorkflowAvailable)),
  }));
  const fallbackProvider = providers.find(provider => provider.is_default)?.id ?? mockProvider.id;
  const draftModel = resolveModel(connections.catalog, draftModelsForKind, draftModels[draftKind] ?? null, fallbackProvider);
  const refineSelection = resolveModel(connections.catalog, legacyModels, refineModel, fallbackProvider);
  const setDraftModel = (value: string) => setDraftModels(current => ({ ...current, [draftKind]: value }));
  const draftPayload = selectionPayload(draftModel);
  const refinePayload = selectionPayload(refineSelection);
  const isMockDraft = Boolean(draftModel.configured?.local);
  const mockDraftUnavailable = isMockDraft &&
    (draftKind === "role" && !defaults.mockRoleAvailable || draftKind === "workflow" && !defaults.mockWorkflowAvailable);
  const canGenerateDraft = catalogReady && (draftKind !== "workflow" || (canDraftWorkflow && !proposedRoles.length)) && !mockDraftUnavailable;

  const proposalListRequest = useRef<AbortController | null>(null);
  const refreshProposals = useCallback(async () => {
    if (!mounted.current || !authoringEnabled) return;
    proposalListRequest.current?.abort();
    const controller = new AbortController();
    proposalListRequest.current = controller;
    setProposalsError(null);
    try {
      const rows = await listAuthorProposals(undefined, controller.signal);
      if (!controller.signal.aborted) setProposals(rows);
    } catch (err) {
      if (!controller.signal.aborted) setProposalsError(err instanceof Error ? err.message : String(err));
    }
  }, [authoringEnabled]);

  useEffect(() => {
    if (activeTab !== "proposals" && !(activeTab === "workflows" && catalogReady && !map && !usableRoles.length)) return;
    let current = true;
    queueMicrotask(() => { if (current) void refreshProposals(); });
    return () => {
      current = false;
      proposalListRequest.current?.abort();
    };
  }, [activeTab, catalogReady, map, usableRoles.length, refreshProposals]);

  const needsProviders = draftOpen || (proposalDetail?.proposal.status === "staged" && !ownerReview);
  useEffect(() => {
    if (!authoringEnabled || !needsProviders) return;
    const controller = new AbortController();
    setProvidersError(null);
    queueMicrotask(() => {
      if (controller.signal.aborted) return;
      void listDrafterProviders(controller.signal).then(rows => {
        if (!controller.signal.aborted) setConfiguredProviders(rows);
      }, err => {
        if (!controller.signal.aborted) setProvidersError(err instanceof Error ? err.message : String(err));
      });
    });
    return () => controller.abort();
  }, [authoringEnabled, needsProviders]);

  const filteredProposals = useMemo(() => {
    const rows = inOrder(proposals ?? []);
    if (statusFilter === "all") return rows;
    return rows.filter((p) => p.status === statusFilter);
  }, [proposals, statusFilter]);
  const canSelectProposals = authoringEnabled && canManageDocuments && Boolean(organizationId);
  const [selectedProposals, setSelectedProposals] = useState<string[]>([]);
  const [bulkReview, setBulkReview] = useState<{ action: BulkAction; proposals: AuthoringProposal[] } | null>(null);
  const selectable = canSelectProposals ? filteredProposals.filter(row => row.status === "staged") : [];
  const selection = selectable.filter(row => selectedProposals.includes(row.id));

  const stagedOrder = useMemo(() => inOrder(proposals ?? []).filter(row => row.order), [proposals]);
  const [orderStatus, setOrderStatus] = useState<{ text: string; failed: boolean } | null>(null);
  const [moving, setMoving] = useState(false);
  const handleMove = async (proposal: AuthoringProposal, position: number) => {
    if (moving) return;
    setMoving(true);
    setOrderStatus(null);
    try {
      const rows = await moveAuthorProposal(proposal.id, position, stagedOrder.map(row => row.id));
      if (!mounted.current) return;
      proposalListRequest.current?.abort();
      setProposals(rows);
      setOrderStatus({ text: `${proposalTitle(proposal)} is now number ${position}.`, failed: false });
    } catch (err) {
      if (!mounted.current) return;
      setOrderStatus({ text: err instanceof Error ? err.message : String(err), failed: true });
      await refreshProposals();
    } finally {
      if (mounted.current) setMoving(false);
    }
  };

  const docLoadReqRef = useRef(0);
  const [loadingDoc, setLoadingDoc] = useState(false);

  const openExistingDoc = useCallback(async (kind: ArtifactKind, id: string, visual = false) => {
    editorVersion.current += 1;
    previewRequest.current += 1;
    const reqId = ++docLoadReqRef.current;
    setLoadingDoc(true);
    setBusy(true);
    setError(null);
    setBanner(null);
    try {
      const doc = await fetchAuthorDoc(kind, id);
      if (reqId !== docLoadReqRef.current) return;
      setFailedDocument(undefined);
      setEditorKind(kind);
      setUndoShadow(null);
      setTargetId(id);
      setDefinitionPath(kind === "policy" ? undefined : doc.target_relpath);
      setNewWorkflow(false);
      setWorkflowMode(undefined);
      setWorkflowIdLocked(kind === "workflow");
      setArtifactMd(doc.markdown);
      setEvalYaml(doc.eval_yaml || "");
      setAttachRolesRaw("");
      setSummary(`Edit ${kind} ${id}`);
      setWorkflowSections({});
      setVisualEdits(undefined);
      const published = { markdown: doc.markdown, evalYaml: doc.eval_yaml || "" };
      setSession(startSession({
        ...newDocumentFields(kind, id, `Edit ${kind} ${id}`), ...published, newWorkflow: false,
        definitionPath: kind === "policy" ? undefined : doc.target_relpath, workflowIdLocked: kind === "workflow",
      }, id, published));
      setPreviewError(null);
      // Offer kept edits before the visual editor covers the page.
      const kept = listStudioDrafts(organizationId).some(draft => draft.kind === kind && (draft.documentId ?? draft.fields.targetId.trim()) === id);
      setVisualOpen(visual && !kept);
      nextFocus.current = kept ? draftChoice : null;
      setPreview(null);
    } catch (err) {
      if (reqId !== docLoadReqRef.current) return;
      setFailedDocument({ kind, id });
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (reqId === docLoadReqRef.current) {
        setLoadingDoc(false);
        setBusy(false);
      }
    }
  }, [organizationId]);

  const requestedWorkflow = activeTab === "workflows" ? searchParams.get("edit") : null;
  const requestedWorkflowVisible = !map || workflows.some(({ id }) => id === requestedWorkflow);
  useEffect(() => {
    if (!requestedWorkflow || !requestedWorkflowVisible || !authoringEnabled || !/^[a-z0-9][a-z0-9-]*$/.test(requestedWorkflow)) return;
    void openExistingDoc("workflow", requestedWorkflow, true);
    const loadId = docLoadReqRef.current;
    return () => {
      if (docLoadReqRef.current === loadId) {
        docLoadReqRef.current += 1;
        setLoadingDoc(false);
        setBusy(false);
      }
    };
  }, [requestedWorkflow, requestedWorkflowVisible, authoringEnabled, openExistingDoc]);

  useEffect(() => {
    if (!authoringEnabled) return;
    let current = true;
    let controller: AbortController | null = null;
    queueMicrotask(() => {
      if (!current || !hasPendingDraft()) return;
      const job = beginAgentJob("resume");
      if (!job) return;
      controller = job;
      void resumeDraft(job.signal).then((draft) => {
        if (job.signal.aborted) return;
        setReadyDraft({ draft, editorVersion: 0, tab: initialTab.current, recovered: true });
      }).catch((err: unknown) => {
        if (job.signal.aborted) return;
        const message = err instanceof Error ? err.message : "";
        setResumeError(jobError(message, "draft") || "Studio could not recover the draft. Open Draft with Agent to try again.");
      }).finally(() => finishAgentJob(job));
    });
    return () => {
      current = false;
      controller?.abort();
    };
  }, [authoringEnabled, beginAgentJob, finishAgentJob]);

  const applyAgentDraft = useCallback(({ draft, recovered }: ReadyDraft) => {
    editorVersion.current += 1;
    previewRequest.current += 1;
    setEditorKind(draft.kind);
    setUndoShadow(null);
    setDefinitionPath(undefined);
    setNewWorkflow(false);
    setWorkflowMode(undefined);
    setWorkflowIdLocked(false);
    setTargetId(draft.target_id);
    setArtifactMd(draft.artifact_markdown);
    setEvalYaml(draft.eval_yaml || "");
    setAttachRolesRaw((draft.attach_roles || []).filter((id) => !map || roles.some((role) => role.id === id)).join(", "));
    setSummary(draft.summary || `Drafted ${draft.target_id}`);
    setWorkflowSections({});
    setVisualEdits(undefined);
    setSession(startSession(newDocumentFields(draft.kind, draft.kind === "workflow" ? "" : `${draft.kind}-custom`)));
    setPreview(null);
    setPreviewError(null);
    setDraftOpen(false);
    setReadyDraft(null);
    setBanner(recovered
      ? `Recovered draft ${draft.target_id}. Review, preview, and stage below.`
      : `Drafted ${draft.target_id} via ${draft.source ? sourceLabel(draft.source) : draft.provider}. Review, preview, and stage below.`);
    setTab(draft.kind === "policy" ? "policies" : draft.kind === "role" ? "roles" : "workflows");
  }, [map, roles, setTab]);

  const canOpenAgentDraft = !busy && catalogReady && !loadingDoc && !visualOpen && !showShadow && !selectedProposalId;
  useEffect(() => {
    if (!readyDraft || readyDraft.draft.source || !canOpenAgentDraft || requestedWorkflow ||
        (readyDraft.recovered && activeTab === "proposals") ||
        readyDraft.tab !== activeTab || readyDraft.editorVersion !== editorVersion.current) return;
    applyAgentDraft(readyDraft);
  }, [readyDraft, canOpenAgentDraft, requestedWorkflow, activeTab, applyAgentDraft]);

  const openEditorForKind = (kind: ArtifactKind) => {
    editorVersion.current += 1;
    previewRequest.current += 1;
    docLoadReqRef.current += 1;
    setLoadingDoc(false);
    setBusy(false);
    const nextId = kind === "policy" ? "policy-custom" : kind === "role" ? "role-custom" : "";
    setEditorKind(kind);
    setUndoShadow(null);
    setDefinitionPath(undefined);
    setNewWorkflow(kind === "workflow");
    setWorkflowMode(undefined);
    setWorkflowIdLocked(false);
    setTargetId(nextId);
    setArtifactMd(undefined);
    setAttachRolesRaw("");
    setEvalYaml("");
    const nextSummary = kind === "workflow" ? "" : `Author ${kind} ${nextId}`;
    setSummary(nextSummary);
    setWorkflowSections({});
    setVisualEdits(undefined);
    setSession(startSession(newDocumentFields(kind, nextId, nextSummary)));
    nextFocus.current = null;
    setPreview(null);
    setPreviewError(null);
    setBanner(null);
  };

  const loadFields = (kind: ArtifactKind, next: DraftFields) => {
    editorVersion.current += 1;
    previewRequest.current += 1;
    setEditorKind(kind);
    setTargetId(next.targetId);
    setDefinitionPath(next.definitionPath);
    setNewWorkflow(next.newWorkflow);
    setWorkflowMode(next.workflowMode);
    setWorkflowIdLocked(next.workflowIdLocked);
    setAttachRolesRaw(next.attachRoles);
    setSummary(next.summary);
    setArtifactMd(next.markdown);
    setEvalYaml(next.evalYaml);
    setWorkflowSections(next.sections);
    setVisualEdits(next.visual);
    setVisualOpen(Boolean(next.visual));
    setUndoShadow(null);
    setPreview(null);
    setPreviewError(null);
    setBanner(null);
    nextFocus.current = editor;
  };

  const restoreDraft = (draft: StudioDraft) => {
    // A new workflow is staged for the selected team, and attached roles belong to one.
    if (draft.team?.id !== teamId && (draft.fields.newWorkflow || draft.fields.attachRoles) &&
        !window.confirm(`These edits were started in ${draft.team ? `the ${draft.team.name} team` : "the whole organization"}. ` +
          `Restore them in ${teamId ? `the ${teamName} team` : "the whole organization"}?`)) return;
    const open = isOpenDocument(draft);
    const next = startSession(open ? session.clean : newDocumentFields(draft.kind, ""),
      open ? session.documentId : draft.documentId, open ? session.published : draft.published);
    moveStudioDraft(draft, { ...draft, id: next.id, documentId: next.documentId, published: next.published, savedAt: Date.now() });
    setSession(next);
    // The document may have been published after a new draft began, so it is no longer new.
    const { newWorkflow, workflowMode, workflowIdLocked, definitionPath } = session.clean;
    const opened = open && draft.fields.targetId.trim() === session.documentId;
    loadFields(draft.kind, opened ? { ...draft.fields, newWorkflow, workflowMode, workflowIdLocked, definitionPath } : draft.fields);
    setTab(draft.kind === "policy" ? "policies" : draft.kind === "role" ? "roles" : "workflows");
  };

  const confirmDiscard = () => window.confirm("Discard these unsaved edits? This cannot be undone.");
  const discardEdits = () => {
    if (confirmDiscard()) loadFields(editorKind, session.clean);
  };
  const discardDraft = (draft: StudioDraft) => {
    if (!confirmDiscard()) return;
    removeStudioDraft(draft);
    nextFocus.current = editor;
  };

  const handlePreview = async () => {
    if (!canSubmit || busy) return;
    const request = ++previewRequest.current;
    const version = editorVersion.current;
    const current = () => mounted.current && previewRequest.current === request;
    setBusy(true);
    setError(null);
    setPreview(null);
    setPreviewError(null);
    setBanner(null);
    try {
      const attach_roles =
        editorKind === "policy"
          ? attachRolesRaw
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean)
          : [];
      const res = await previewAuthorProposal({
        kind: editorKind,
        target_id: targetId.trim(),
        target_relpath: definitionPath,
        workflow_team_id: workflowTeamId,
        create_workflow: createWorkflow,
        artifact_markdown: artifactMd,
        attach_roles,
        eval_yaml: chatPolicy ? null : evalYaml.trim() || null,
      });
      if (!current() || editorVersion.current !== version) return;
      if (editorKind === "workflow") {
        const mismatch = workflowModeError(workflowMode, res.workflow);
        if (mismatch) throw new Error(mismatch);
        setCheckedSource(workflowSource);
      }
      setPreview(res);
    } catch (err) {
      if (!current() || editorVersion.current !== version) return;
      setPreviewError(editorKind === "workflow" && err instanceof Error ? err.message :
        "The change preview could not be generated. The draft is still available for review; no change was staged.");
    } finally {
      if (current()) setBusy(false);
    }
  };

  const proposalHeader = proposalDetail?.proposal ?? proposals?.find(row => row.id === selectedProposalId);
  const [proposalError, setProposalError] = useState<string | null>(null);
  const [promotionError, setPromotionError] = useState<string | null>(null);
  const proposalRequest = useRef(0);
  const proposalAbort = useRef<AbortController | null>(null);
  useEffect(() => () => proposalAbort.current?.abort(), []);
  const stopRefinement = useCallback(() => {
    const job = agentJob.current;
    if (job?.kind !== "refine") return;
    job.controller.abort();
    finishAgentJob(job.controller);
  }, [finishAgentJob]);
  useEffect(() => () => stopRefinement(), [activeTab, stopRefinement]);
  const handleOpenProposal = useCallback(async (id: string) => {
    const request = ++proposalRequest.current;
    proposalAbort.current?.abort();
    const controller = new AbortController();
    proposalAbort.current = controller;
    stopRefinement();
    setSelectedProposalId(id);
    setTeamChoice(undefined);
    setTeamError(null);
    setProposalDetail(null);
    setProposalError(null);
    setReviewActionError(null);
    setReviewNotice(null);
    setPromotionError(null);
    setConfirmWeakening(false);
    setRefineFeedback("");
    setRefinement(null);
    setRefineError(null);
    setError(null);
    try {
      const detail = await getAuthorProposal(id, true, controller.signal, organization);
      if (mounted.current && request === proposalRequest.current) {
        setProposalDetail(detail);
        setFeedbackDraft(metadataDraft(detail.feedback_metadata));
      }
    } catch (err) {
      if (mounted.current && request === proposalRequest.current) setProposalError(err instanceof Error ? err.message : String(err));
    }
  }, [organization, stopRefinement]);

  const linkedProposal = activeTab === "proposals" ? searchParams.get("proposal") : null;
  const closeProposal = () => {
    proposalRequest.current += 1;
    proposalAbort.current?.abort();
    stopRefinement();
    setSelectedProposalId(null);
    setProposalDetail(null);
    if (linkedProposal) setSearchParams(current => {
      const next = new URLSearchParams(current);
      next.delete("proposal");
      return next;
    }, { replace: true });
  };
  useEffect(() => {
    if (authoringEnabled && linkedProposal && /^[a-z0-9][a-z0-9-]*$/.test(linkedProposal)) {
      void handleOpenProposal(linkedProposal);
    }
  }, [authoringEnabled, handleOpenProposal, linkedProposal]);

  const handleSaveFeedbackMetadata = async () => {
    if (busy || !proposalDetail?.feedback_review_revision || !metadataDirty) return;
    const request = proposalRequest.current;
    setBusy(true);
    setReviewActionError(null);
    setReviewNotice(null);
    try {
      const next = await editFeedbackMetadata(
        organization, proposalDetail.proposal.id, proposalDetail.feedback_review_revision, newMetadata,
      );
      if (mounted.current && request === proposalRequest.current) {
        setProposalDetail(next);
        setFeedbackDraft(metadataDraft(next.feedback_metadata));
        setReviewNotice("Metadata saved. Review the updated changes before approving.");
      }
      void refreshProposals();
    } catch (err) {
      if (request === proposalRequest.current) setReviewActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleStageSharedAssignment = async () => {
    if (busy || !proposalDetail?.feedback_review_revision || !proposalDetail.shared_policy || !canManageDocuments) return;
    const request = proposalRequest.current;
    setBusy(true);
    setReviewActionError(null);
    try {
      const { proposals: revisions } = await stageSharedPolicyAssignment(organization, proposalDetail.proposal.id,
        proposalDetail.feedback_review_revision, proposalDetail.shared_policy.id);
      if (mounted.current && request === proposalRequest.current && revisions[0]) {
        setSearchParams(current => {
          const next = new URLSearchParams(current);
          next.set("proposal", revisions[0].id);
          return next;
        }, { replace: true });
        setBanner("Shared assignment staged. Review the role change before approving.");
      }
      void refreshProposals();
    } catch (err) {
      if (request === proposalRequest.current) setReviewActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleStage = async () => {
    if (!canSubmit || (editorKind === "workflow" && !workflowChecked)) return;
    setBusy(true);
    setError(null);
    setBanner(null);
    try {
      const attach_roles =
        editorKind === "policy"
          ? attachRolesRaw
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean)
          : [];
      const res = await stageAuthorProposal({
        kind: editorKind,
        target_id: targetId.trim(),
        target_relpath: definitionPath,
        workflow_team_id: workflowTeamId,
        create_workflow: createWorkflow,
        artifact_markdown: artifactMd,
        attach_roles,
        eval_yaml: chatPolicy ? null : evalYaml.trim() || null,
        summary: summary.trim() || `Stage ${editorKind} ${targetId.trim()}`,
      });
      // Edits that were not applied to the Markdown were not staged, so they stay unsaved. The owner may have left Studio by now.
      const next = { ...session, id: newDraftId(), clean: { ...fields, sections: {}, visual: undefined } };
      if (sameFields(fields, next.clean)) removeStudioDraft(currentDraft(session));
      else moveStudioDraft(currentDraft(session), currentDraft(next));
      setSession(current => current === session ? next : current);
      setBanner(`Staged proposal ${res.proposal.id}`);
      setUndoShadow(null);
      setTab("proposals");
      if (activeTab === "proposals") void refreshProposals();
      await handleOpenProposal(res.proposal.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDraftWithAgent = async () => {
    if (busy || readyDraft || !canGenerateDraft || !draftPrompt.trim() || !draftPayload || (draftModel.model && connections.busy)) return;
    setDraftModel(draftModel.value);
    const controller = beginAgentJob("draft");
    if (!controller) return;
    const version = editorVersion.current;
    setError(null);
    setDraftError(null);
    setDraftFailed(false);
    setResumeError(null);
    setBanner(null);
    try {
      const draft = await draftWithAgent({
        ...draftPayload,
        kind: draftKind,
        target_id: draftTargetId.trim() || undefined,
        prompt: draftPrompt.trim(),
      }, controller.signal);
      if (controller.signal.aborted) return;
      setReadyDraft({ draft, editorVersion: version, tab: activeTab, recovered: false });
    } catch (err) {
      if (controller.signal.aborted) return;
      const message = err instanceof Error ? err.message : "";
      setDraftFailed(message !== "REFUSE_WORKFLOW_ROLES");
      const failedJob = jobError(message, "draft");
      if (failedJob) {
        setDraftError(failedJob);
      } else if (message === "REFUSE_WORKFLOW_DRAFT") {
        setDraftError("The workflow failed validation. Check the roles and communication paths in your prompt and try again. Your prompt is still in this form.");
      } else if (message === "REFUSE_WORKFLOW_ROLES") {
        setDraftError("Add an active role to this organization before drafting a workflow.");
      } else {
        setDraftError(providerError(message, draftModel.model?.provider) ?? (message === "REFUSE_RESULT"
          ? "The response failed validation. Your prompt is still here."
          : "Studio could not draft with this model. Check the connection and try again."));
      }
    } finally {
      finishAgentJob(controller);
    }
  };

  const workflowProposal = proposalDetail?.proposal.kind === "workflow" ? proposalDetail.proposal : null;
  const assignment = workflowProposal && workflowAssignment(workflowProposal, groups, assignableTeams,
    organizationId, authoringEnabled && canManageDocuments);
  const linked = assignment?.current ?? [];
  const choices = (groups ?? []).filter(team => assignableTeams.includes(team.id) && !linked.includes(team));
  const destination = choices.find(team => team.id === (teamChoice ?? searchParams.get("group")));

  const stagedProposalId = proposalDetail?.proposal.status === "staged" ? proposalDetail.proposal.id : undefined;
  const checksProposalRuns = Boolean(authoringEnabled && canManageDocuments && organizationId && stagedProposalId);
  const proposalRuns = useRunControls(checksProposalRuns ? organizationId : undefined, stagedProposalId);
  const visibleBlockers = visibleRunControls(proposalRuns.runs ?? [], teamId);
  const blockersClear = checksProposalRuns && canPromoteProposal(proposalRuns.runs,
    proposalRuns.checking || proposalRuns.verifying || Boolean(proposalRuns.mutation), proposalRuns.sessions.length);

  const orderBlock = orderHold(proposalDetail?.order, proposalRecordName) ?? proposalDetail?.workflow_error;

  const handlePromote = async () => {
    if (!proposalDetail || busy) return;
    const { kind, target_id, status, id } = proposalDetail.proposal;
    const promote = status === "staged";
    const team = kind === "workflow" ? (managerScope ? assignment?.manualTeam : destination) : undefined;
    if (promote && (!blockersClear || orderBlock || (ownerReview && !ownerCanApprove))) return;
    if (!promote && (status !== "promoted" || !team)) return;
    const request = proposalRequest.current;
    setBusy(true);
    setError(null);
    setTeamError(null);
    setReviewActionError(null);
    setPromotionError(null);
    try {
      if (promote) await approveReviewedProposal(organization, proposalDetail, confirmWeakening);
      // An explicit Studio assignment stays bound to the organization even
      // if the user navigates while it is pending.
      let linkError: string | null = null;
      if (team) {
        try {
          await addTeamWorkflow(organization, team.id, target_id);
        } catch (err) {
          linkError = "The workflow is live. Could not confirm assignment to " + team.name +
            ". " + (err instanceof Error ? err.message : "Check the team and retry.");
        }
      }
      if (!mounted.current) return;
      const message = promote ? (ownerReview ? "Approved and published the change." : `Promoted ${target_id} to live knowledge.`) : `${target_id} is live.`;
      setBanner(linkError ?? (message + (team ? ` Added to ${team.name}.` :
        kind === "role" && map ? " Check the role picker when editing a workflow step." : "")));
      await Promise.all([refreshCatalog(), refreshProposals()]);
      if (mounted.current && proposalRequest.current === request) {
        await handleOpenProposal(id);
        if (linkError && proposalRequest.current === request + 1) {
          setTeamChoice(team?.id);
          setTeamError(linkError);
        }
      }
    } catch (err) {
      if (mounted.current && proposalRequest.current === request) {
        setPromotionError(err instanceof Error ? err.message : String(err));
        if (promote) proposalRuns.refresh();
      }
    } finally {
      setBusy(false);
    }
  };

  const handleDiscard = async () => {
    if (!proposalDetail || (ownerReview && !canManageDocuments)) return;
    setBusy(true);
    setError(null);
    try {
      await discardAuthorProposal({
        id: proposalDetail.proposal.id,
        reason: "Discarded from Studio",
      });
      setBanner(`Discarded proposal ${proposalDetail.proposal.id}.`);
      await refreshProposals();
      await handleOpenProposal(proposalDetail.proposal.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRefineProposal = async () => {
    if (busy || refinement || ownerReview || !proposalDetail || !refineFeedback.trim() || !refinePayload || (refineSelection.model && connections.busy)) return;
    const controller = beginAgentJob("refine");
    if (!controller) return;
    setRefineModel(refineSelection.value);
    setError(null);
    setRefineError(null);
    setRefineFailed(false);
    try {
      const refined = await refineWithAgent({
        ...refinePayload,
        proposal: {
          kind: proposalDetail.proposal.kind,
          target_id: proposalDetail.proposal.target_id,
          artifact_markdown: proposalDetail.artifact_markdown,
          eval_yaml: proposalDetail.eval_yaml,
          attach_roles: proposalDetail.proposal.attach_roles,
        },
        feedback: refineFeedback.trim(),
      }, controller.signal);
      if (controller.signal.aborted) return;
      setRefinement(refined);
    } catch (err) {
      if (controller.signal.aborted) return;
      const message = err instanceof Error ? err.message : "";
      setRefineFailed(true);
      setRefineError(jobError(message, "refinement") ?? providerError(message, refineSelection.model?.provider) ?? (message === "REFUSE_RESULT"
        ? "The agent did not return a valid refinement. Check your feedback and try again."
        : "Studio could not refine the proposal. Try again."));
    } finally {
      finishAgentJob(controller);
    }
  };

  const acceptRefinement = async () => {
    if (busy || ownerReview || !refinement || !proposalDetail || proposalDetail.proposal.status !== "staged") return;
    const refined = refinement;
    setBusy(true);
    setRefineError(null);
    try {
      await stageAuthorProposal({
        proposal_id: proposalDetail.proposal.id,
        workflow_team_id: proposalDetail.proposal.workflow_team_id,
        create_workflow: proposalDetail.proposal.create_workflow,
        kind: refined.kind,
        target_id: refined.target_id,
        artifact_markdown: refined.artifact_markdown,
        eval_yaml: refined.eval_yaml || null,
        attach_roles: refined.attach_roles,
        summary: refined.summary,
      });
      if (!mounted.current) return;
      setRefineFeedback("");
      setBanner(`Re-staged ${refined.target_id} · ${refined.source ? sourceLabel(refined.source) : refined.provider}.`);
      await refreshProposals();
      if (mounted.current) await handleOpenProposal(proposalDetail.proposal.id);
    } catch {
      if (mounted.current) setRefineError("Studio could not stage the refinement. Your suggested changes are still here.");
    } finally {
      if (mounted.current) setBusy(false);
    }
  };

  const drySummary = proposalDetail?.dry_run_summary || proposalDetail?.proposal.dry_run_summary;
  const weakeningDetected = Boolean(
    proposalDetail?.security_weakening_detected ?? proposalDetail?.proposal.security_weakening_detected,
  );
  const warnings = proposalDetail?.warnings ?? proposalDetail?.proposal.warnings ?? [];
  const reviewError = proposalDetail?.feedback_review_error ?? proposalDetail?.manager_review_error ?? proposalDetail?.policy_review_error;
  const ownerCanApprove = canManageDocuments && !reviewError && !weakeningDetected &&
    (feedbackScope ? feedbackScope.organization_id === organization && !metadataDirty && Boolean(proposalDetail?.feedback_review_revision)
      : managerScope ? managerScope.organization_id === organization && Boolean(proposalDetail?.manager_review_revision)
      : Boolean(proposalDetail?.policy_review_revision));

  return (
    <Page
      title={activeTab === "guides" ? "Guides" : "Review changes"}
      lede={activeTab === "guides" ? "Write the steps and references agents can open as they work."
        : "Inspect proposed instructions and their test impact before deciding what to do next."}
    >
      {!authoringEnabled ? (
        <div className="mb-4 flex items-center gap-2 rounded-control border border-border bg-surface-subtle px-4 py-2.5 text-sm text-ink-2">
          <AlertTriangle size={16} className="shrink-0 text-warn" />
          {isPhoneView() ? <span>Studio is read-only on your phone. To decide on staged changes, <a href="/" className="font-semibold underline">open Approve proposals</a>.</span>
          : <span>
            Read-only preview mode — authoring actions (Edit, Preview, Stage, Draft with Agent) require the local Vite
            dev server on <code className="font-mono text-xs">localhost</code>.
          </span>}
        </div>
      ) : null}
      {activeTab !== "guides" && authoringEnabled && canStartRun && organization &&
        <ErrorBoundary variant="panel" name="Watchdog"><WatchdogPanel organization={organization} teamId={teamId} team={map}
          startOpen={searchParams.get("watchdog") === "open"} onOpened={forgetWatchdogLink} /></ErrorBoundary>}
      <ErrorBanner message={error} title="Authoring error" />
      {needsProviders && <ErrorBanner message={providersError} title="Draft providers unavailable" />}
      <ErrorBanner message={catalogError} title="Team catalog unavailable" />
      {catalogError && <button type="button" className="rr-focus mb-3 text-sm font-semibold text-accent-mid hover:underline"
        onClick={() => void refreshCatalog()}>Retry catalog</button>}
      {canTransferPacks && packReview && <PackReview target={packReview}
        organization={organization} organizationName={organizationName}
        onClose={() => setPackReview(undefined)}
        onApplied={result => {
          const added = result.items.filter(item => item.action !== "reuse").length;
          setBanner(added
            ? `Pack import complete. Added ${added} ${added === 1 ? "item" : "items"} to the organization.`
            : "Pack import complete. All items already exist in the organization.");
          void refreshCatalog();
        }}
        onWorkflows={() => {
          setPackReview(undefined);
          setTab("workflows");
        }} />}
      <ErrorBanner message={resumeError} title="Draft recovery error" />
      {pendingJob === "resume" && (
        <div className="mb-4 rounded-control border border-border bg-surface-subtle px-4 py-2.5">
          <JobStatus>Recovering your draft…</JobStatus>
        </div>
      )}
      {readyDraft && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-control border border-border bg-surface-subtle px-4 py-2.5 text-sm">
          <p role="status">
            {readyDraft.draft.source && <span className="block font-semibold">Draft from {sourceLabel(readyDraft.draft.source)}</span>}
            {readyDraft.recovered ? "Your recovered draft is ready." : "Your agent draft is ready."} Opening it will replace what is in the editor.
          </p>
          <button type="button" disabled={!canOpenAgentDraft} onClick={() => applyAgentDraft(readyDraft)}
            className="rounded-control border border-border bg-surface px-2.5 py-1 text-xs font-medium disabled:opacity-50">
            {readyDraft.recovered ? "Open recovered draft" : "Open agent draft"}
          </button>
          <button type="button" disabled={busy} onClick={() => setReadyDraft(null)} className="text-xs underline">
            Keep current draft
          </button>
        </div>
      )}
      {requestedWorkflow && catalogReady && !requestedWorkflowVisible && (
        <ErrorBanner message="Choose a workflow from this team to edit." title="Workflow outside this team" />
      )}
      {visualOpen && authoringEnabled && editorKind === "workflow" && <WorkflowEditor
        key={workflowSource}
        id={targetId.trim()} path={definitionPath} markdown={artifactMd} evalYaml={evalYaml}
        expectedMode={workflowMode}
        workflowTeamId={workflowTeamId}
        createWorkflow={createWorkflow}
        allowedRoles={workflowTeamId && map ? scopedDefinitions(roles, activeRoles).map(role => role.id) : undefined}
        initialEdits={visualEdits}
        onEdits={setVisualEdits}
        onClose={() => {
          setVisualOpen(false);
          if (requestedWorkflow) setTab("workflows", true);
        }}
        onApply={(markdown, checked) => {
          editorVersion.current += 1;
          setVisualOpen(false);
          if (requestedWorkflow) setTab("workflows", true);
          setArtifactMd(markdown);
          setVisualEdits(undefined);
          setWorkflowIdLocked(true);
          setCheckedSource(JSON.stringify([scopedTarget, definitionPath, markdown, evalYaml.trim(), workflowMode, workflowTeamId, createWorkflow]));
          setPreview(checked);
          setPreviewError(null);
          setBanner(null);
          requestAnimationFrame(() => editor.current?.scrollIntoView({block: "start"}));
        }}
      />}
      {banner ? (
        <div className="mb-4 flex items-center gap-2 rounded-control border border-pass/30 bg-pass-tint px-4 py-2.5 text-sm text-pass">
          <CheckCircle2 size={16} />
          <span>{banner}</span>
        </div>
      ) : null}

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <SubTabs
          ariaLabel="Studio sections"
          active={activeTab}
          onChange={(id) => {
            if (id !== activeTab) {
              editorVersion.current += 1;
              stopRefinement();
              closeShadow();
            }
            // Only follow a tab change while the initial starter is untouched.
            if (id !== "proposals" && id !== "guides" && !busy && !edited && !summary && !evalYaml && !attachRolesRaw &&
                (editorKind !== "workflow" || (!workflowMode && !targetId)) && draftMarkdown === undefined) {
              const kind = id === "roles" ? "role" : id === "workflows" ? "workflow" : "policy";
              const nextId = kind === "role" ? "role-custom" : kind === "workflow" ? "" : "policy-new-rule";
              setEditorKind(kind);
              setDefinitionPath(undefined);
              setNewWorkflow(kind === "workflow");
              setWorkflowIdLocked(false);
              setTargetId(nextId);
              setSession(startSession(newDocumentFields(kind, nextId)));
              setPreview(null);
            }
            setTab(id);
          }}
          tabs={[
            { id: "policies", label: "Policies", count: policies.length },
            { id: "roles", label: "Roles", count: roles.length },
            { id: "workflows", label: "Workflows", count: workflows.length },
            { id: "guides", label: "Guides" },
            {
              id: "proposals",
              label: "Organization proposals",
              count: proposals?.filter((p) => p.status === "staged").length,
            },
          ]}
        />
      </div>

      {activeTab !== "guides" && <OrganizationManager
        scope={scopeLabel || organization}
        enabled={authoringEnabled && canManageDocuments}
        busy={busy}
        open={draftOpen}
        onToggle={() => {
          if (!draftOpen && !draftPrompt && !draftTargetId) {
            setDraftKind(activeTab === "roles" ? "role" : activeTab === "workflows" ? "workflow" : "policy");
          }
          setDraftOpen(value => !value);
        }}
      />}

      {authoringEnabled && canManageDocuments && activeTab === "workflows" && (
        <WorkflowSetup organization={organization} organizationId={organizationId} workflows={canStartRun ? workflows : []}
          catalogWorkflows={catalogWorkflows} map={teamId ? map : organizationMap} teams={installedTeams} teamId={teamId} />
      )}

      {activeTab !== "guides" && draftOpen && authoringEnabled && canManageDocuments ? (
        <section id="manager-draft" className="mb-6 rounded-control border border-accent/40 bg-surface p-4 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              <Sparkles size={15} className="text-accent-mid" />
              Organization Manager · Draft with Agent
            </h2>
            <button
              type="button"
              disabled={pendingJob === "draft"}
              onClick={() => setDraftOpen(false)}
              className="text-xs text-muted hover:text-fg disabled:opacity-50"
            >
              Close
            </button>
          </div>
          <fieldset disabled={pendingJob === "draft" || pendingJob === "resume"}
            aria-busy={pendingJob === "draft" || pendingJob === "resume"}
            className="min-w-0 disabled:opacity-50">
            <div className="grid gap-3 md:grid-cols-3">
              <ModelPicker setup={connections} legacy={draftModelsForKind} value={draftModel.value}
                onChange={value => { setDraftModel(value); setDraftError(null); }}
                disabled={busy} unavailable={draftModel.unavailable} failed={draftFailed && Boolean(draftError)} />
              <label className="flex flex-col gap-1 text-xs">
                <span className="font-medium text-secondary">Artifact Kind</span>
                <select
                  value={draftKind}
                  onChange={(e) => setDraftKind(e.target.value as ArtifactKind)}
                  className="rounded-control border border-border bg-page px-2.5 py-1.5 text-sm"
                >
                  <option value="policy">Policy</option>
                  <option value="role">Role</option>
                  <option value="workflow">Workflow</option>
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs">
                <span className="font-medium text-secondary">Target ID (optional slug)</span>
                <input
                  type="text"
                  value={draftTargetId}
                  onChange={(e) => setDraftTargetId(e.target.value)}
                  placeholder="e.g. policy-audit-log"
                  className="rounded-control border border-border bg-page px-2.5 py-1.5 font-mono text-sm"
                />
              </label>
            </div>
            {draftPayload && !draftModel.configured?.local && <p className="mt-2 text-xs text-secondary">
              {draftModel.model?.provider === "claude-code" ? "Preview what you’ll share before you send the prompt."
                : <>Drafting shares the description and relevant definition IDs with {draftModel.model ? sourceLabel(draftModel.model) : draftModel.configured?.label}.</>}
            </p>}
            <label className="mt-3 flex flex-col gap-1 text-xs">
              <span className="font-medium text-secondary">Describe what you want to enforce or automate</span>
              <textarea
                rows={3}
                value={draftPrompt}
                onChange={(e) => setDraftPrompt(e.target.value)}
                placeholder="e.g. Require all API routes to validate request schemas and redact PII from error logs..."
                className="rounded-control border border-border bg-page p-2.5 text-sm"
              />
            </label>
            {catalogReady && draftKind === "workflow" && (!canDraftWorkflow || proposedRoles.length > 0) ? (
              <p className="mt-2 text-xs text-secondary">Create and promote a role before starting a workflow draft.</p>
            ) : catalogReady && mockDraftUnavailable ? (
              <p className="mt-2 text-xs text-secondary">Mock uses starter definitions that are unavailable in this scope. Use the manual editor or choose another provider.</p>
            ) : null}
            <div className="mt-3 flex justify-end gap-2">
              <button
                type="button"
                disabled={busy || Boolean(readyDraft) || !canGenerateDraft || !draftPrompt.trim() || !draftPayload || Boolean(draftModel.model && connections.busy)}
                onClick={handleDraftWithAgent}
                className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
              >
                <Sparkles size={14} />
                {pendingJob === "draft" ? "Drafting…" : draftModel.model?.provider === "claude-code" ? "Ask Claude" : "Generate Draft"}
              </button>
            </div>
          </fieldset>
          {pendingJob === "draft" && <div className="mt-3"><JobStatus>Generating your draft…</JobStatus></div>}
          {draftError && <div className="mt-3"><ErrorBanner message={draftError} title="Draft generation error" /></div>}
        </section>
      ) : null}

      {activeTab === "guides" ? (
        <Guides organization={organization} teamId={canManageDocuments ? teamId : undefined} scopeLabel={scopeLabel}
          teams={snapshot.teamsLoaded ? installedTeams : undefined} available={authoringEnabled} />
      ) : activeTab === "proposals" ? (
        <section className="space-y-4">
          {map && <p className="text-sm text-secondary">Proposals and approvals apply to the whole organization.</p>}
          <div className="flex flex-wrap items-center gap-2">
            {["all", "staged", "promoted", "discarded"].map((st) => (
              <button
                key={st}
                type="button"
                onClick={() => setStatusFilter(st)}
                className={`rounded-full border px-3 py-1 text-xs font-medium ${
                  statusFilter === st
                    ? "border-accent bg-accent-tint text-accent-mid"
                    : "border-border bg-surface text-secondary hover:bg-page"
                }`}
              >
                {st}
              </button>
            ))}
          </div>

          <ErrorBanner message={proposalsError} title="Proposals unavailable" />
          {proposalsError && <button type="button" className="rr-focus text-sm font-semibold text-accent-mid hover:underline"
            onClick={() => void refreshProposals()}>Retry proposals</button>}
          {authoringEnabled && !proposals && !proposalsError ? <JobStatus>Loading proposals…</JobStatus>
          : !proposals && proposalsError ? null
          : filteredProposals.length === 0 ? (
            <EmptyState
              title="No proposals in queue"
              hint="Stage a new policy, role, or workflow from the tabs above or use Draft with Agent."
            />
          ) : (
            <>
            {selectable.length > 0 && <BulkProposalBar total={selectable.length} selected={selection.length} disabled={busy}
              onAction={action => setBulkReview({ action, proposals: selection })} onClear={() => setSelectedProposals([])} />}
            {stagedOrder.length > 0 && <p className="text-sm text-secondary">Approve staged proposals from number 1 down.
              Policies come first, then the roles that use them, then the workflows that use those roles.
              An edit to a live role goes before a policy that will be added to it.</p>}
            <p role={orderStatus?.failed ? "alert" : "status"} className={orderStatus ? `text-sm ${orderStatus.failed ? "text-fail" : "text-secondary"}` : "sr-only"}>
              {orderStatus?.text}</p>
            <div className="overflow-x-auto rounded-control border border-border bg-surface">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border bg-page text-xs text-muted">
                  <tr>
                    {selectable.length > 0 && <th className="w-12 p-0">
                      <label className="flex min-h-11 cursor-pointer items-center justify-center">
                        <input type="checkbox" aria-label="Select all staged proposals" className="rr-focus size-4"
                          checked={selection.length === selectable.length}
                          ref={input => { if (input) input.indeterminate = selection.length > 0 && selection.length < selectable.length; }}
                          onChange={event => setSelectedProposals(event.target.checked ? selectable.map(row => row.id) : [])} />
                      </label>
                    </th>}
                    {stagedOrder.length > 0 && <th className="px-2 py-2.5">Order</th>}
                    <th className="px-4 py-2.5">Proposed change</th>
                    <th className="px-4 py-2.5">Affected record</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-4 py-2.5">Test results</th>
                    <th className="px-4 py-2.5">Updated</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {filteredProposals.map((p) => (
                    <tr
                      key={p.id}
                      className={`${typeClass("proposal")} cursor-pointer border-l-4 border-l-[var(--rr-edge)] hover:bg-page`}
                    >
                      {selectable.length > 0 && <td className="p-0">
                        {p.status === "staged" && <label className="flex min-h-16 cursor-pointer items-center justify-center">
                          <input type="checkbox" aria-label={`Select ${proposalTitle(p)}`} className="rr-focus size-4"
                            checked={selectedProposals.includes(p.id)}
                            onChange={event => {
                              const checked = event.target.checked;
                              setSelectedProposals(ids => checked ? [...ids, p.id] : ids.filter(id => id !== p.id));
                            }} />
                        </label>}
                      </td>}
                      {stagedOrder.length > 0 && <td className="px-2 py-3">
                        {p.order && <div className="flex items-center gap-1">
                          <span className="num min-w-6 text-center font-semibold">{p.order.position}</span>
                          {canSelectProposals && <span className="flex flex-col">
                            {([["up", -1, ChevronUp], ["down", 1, ChevronDown]] as const).map(([label, step, Icon]) => {
                              const to = p.order!.position + step;
                              return <button key={label} type="button" aria-label={`Move ${proposalTitle(p)} ${label}`}
                                disabled={moving || busy || to < 1 || to > stagedOrder.length} onClick={() => void handleMove(p, to)}
                                className="rr-focus flex h-6 w-8 items-center justify-center rounded-control text-secondary hover:bg-surface disabled:opacity-30">
                                <Icon size={14} /></button>;
                            })}
                          </span>}
                        </div>}
                      </td>}
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <button type="button" onClick={() => handleOpenProposal(p.id)} className="rr-focus min-h-10 min-w-0 break-words rounded-control text-left text-sm font-semibold underline decoration-border underline-offset-4 hover:decoration-current">{proposalTitle(p)}</button>
                          {p.security_weakening_detected ? (
                            <span className="inline-flex items-center gap-1 rounded border border-warn/40 bg-warn-tint px-1.5 py-0.5 text-[11px] text-warn">
                              <AlertTriangle size={12} />
                              Weakening
                            </span>
                          ) : null}
                        </div>
                        <div className="mt-1 flex items-center gap-2"><RecordType kind="proposal" compact /><span className="text-xs text-secondary">{p.feedback_scope ? "From chat"
                          : p.manager_scope ? "Organization manager" : "Previewed change"}</span></div>
                        {orderHold(p.order, proposalRecordName) && <p className="mt-1 text-xs text-warn">{orderHold(p.order, proposalRecordName)}</p>}
                        {p.order?.changed && <p className="mt-1 text-xs text-warn">Needs another look. The live {p.kind} changed after this was staged.</p>}
                      </td>
                      <td className="px-4 py-3"><RecordType kind={p.kind} compact /></td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <StatusBadge status={p.status} />
                      </td>
                      <td className="num px-4 py-3 text-xs">
                        {p.dry_run_summary ? <><div>{p.dry_run_summary.before_passed} of {p.dry_run_summary.before_total} passed before</div><div className="mt-1">{p.dry_run_summary.after_passed} of {p.dry_run_summary.after_total} passed after</div><div className="mt-1 flex flex-wrap gap-x-2"><span className="text-pass">+{p.dry_run_summary.newly_passing.length} newly pass</span><span className="text-fail">−{p.dry_run_summary.newly_failing.length} newly fail</span></div></> : "No preview results reported"}
                      </td>
                      <td className="num px-4 py-3 text-xs text-muted">{p.updated_at}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            </>
          )}
        </section>
      ) : (
        <>
        {catalogReady && <OtherDrafts drafts={savedDrafts.filter(draft => !isOpenDocument(draft))} documentOf={documentOf}
          unavailable={draft => draft.kind === failedDocument?.kind && documentOf(draft) === failedDocument.id}
          disabled={busy} onRestore={restoreDraft} onDiscard={discardDraft}
          onOpen={(draft, id) => {
            setTab(draft.kind === "policy" ? "policies" : draft.kind === "role" ? "roles" : "workflows");
            void openExistingDoc(draft.kind, id);
          }} />}
        <div className="grid gap-6 lg:grid-cols-12">
          <section className="space-y-3 lg:col-span-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-sm font-semibold">
                {activeTab === "policies" ? (
                  <ShieldCheck size={15} />
                ) : activeTab === "roles" ? (
                  <UserCheck size={15} />
                ) : (
                  <GitBranch size={15} />
                )}
                Active {activeTab}{map ? ` · ${scopeLabel}` : ""}
              </h2>
              <div className="flex flex-wrap items-center gap-2">
                {activeTab === "policies" && authoringEnabled && canManageDocuments && policies.length > 0 &&
                  <button type="button" onClick={() => setBulkMetadata(true)}
                    className="rr-focus rounded-control border border-border bg-surface px-2.5 py-1 text-xs font-medium hover:bg-page">
                    Bulk edit metadata
                  </button>}
                {canTransferPacks && <button type="button"
                  onClick={() => setPackReview({ action: "export", kind: "organization", id: organizationId })}
                  className="rr-focus rounded-control border border-border bg-surface px-2.5 py-1 text-xs font-medium hover:bg-page">
                  Export organization pack
                </button>}
                {canTransferPacks && <button type="button"
                  onClick={() => setPackReview({ action: "import" })}
                  className="rr-focus rounded-control border border-border bg-surface px-2.5 py-1 text-xs font-medium hover:bg-page">
                  Import pack
                </button>}
                <button
                  type="button"
                  disabled={tagPending}
                  onClick={() =>
                    openEditorForKind(
                      activeTab === "roles" ? "role" : activeTab === "workflows" ? "workflow" : "policy",
                    )
                  }
                  className="rounded-control border border-border bg-surface px-2.5 py-1 text-xs font-medium hover:bg-page"
                >
                  + New {activeTab === "policies" ? "policy" : activeTab === "roles" ? "role" : "workflow"}
                </button>
              </div>
            </div>

            {activeTab === "policies" ? <FolderAccessPolicy /> : null}
            {activeTab === "roles" && roles.length > 0 && <input type="search" aria-label="Search roles"
              placeholder="Search roles by name, ID or tag" value={roleQuery} onChange={event => setRoleQuery(event.target.value)}
              className="rr-focus min-h-11 w-full rounded-control border border-border bg-page px-3 text-sm" />}
            {showRoleTags && tagLoadError && <p role="alert" className="text-xs text-warn">
              Role tags could not load. Refresh the page to try again.
            </p>}

            {!catalogReady && !catalogError ? <JobStatus>Loading team catalog…</JobStatus>
              : catalogReady && (activeTab === "workflows" ? workflows : activeTab === "roles" ? roles : policies).length === 0 ? (
              <EmptyState title={`No ${activeTab} ${map ? "in this team" : "yet"}`} hint={map
                ? "Team membership comes from the active team configuration. New definitions are proposed at the organization level."
                : "Select New to start a draft."} />
            ) : activeTab === "workflows" ? (
              <div className="space-y-2">
                {workflows.map((wf) => (
                  <div
                    key={wf.id}
                    className="rounded-control border border-border bg-surface p-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-fg">{wf.id}</span>
                      <div className="flex items-center gap-2">
                        {canTransferPacks && <ExportPackButton kind="workflow" id={wf.id} onOpen={setPackReview} />}
                        <button
                          type="button"
                          disabled={loadingDoc}
                          onClick={() => {
                            void openExistingDoc("workflow", wf.id);
                          }}
                          className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-page disabled:opacity-50"
                        >
                          Edit
                        </button>
                      </div>
                    </div>
                    <div className="mt-2">
                      <ChipList items={wf.steps} limit={6} />
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="space-y-2">
                {activeTab === "roles" && !matchingRoles.length && <p role="status" className="text-sm text-secondary">
                  {showRoleTags && !roleTagIndex && !tagLoadError ? "Loading role tags…" : "No roles match your search."}
                </p>}
                {(activeTab === "policies" ? policies : matchingRoles).map((doc) => {
                  const policy = activeTab === "policies" ? policyCards.get(doc.id) : undefined;
                  return <div
                    key={doc.id}
                    className="rounded-control border border-border bg-surface p-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="min-w-0 break-words">
                        <span className="font-semibold text-fg">{policy?.name || (activeTab === "roles" && roleNames.get(doc.id)) || doc.id}</span>
                        {activeTab === "roles" && roleNames.get(doc.id) && <span className="block text-muted">{doc.id}</span>}
                      </div>
                      <div className="flex items-center gap-2">
                        {canTransferPacks && <ExportPackButton kind={activeTab === "roles" ? "role" : "policy"}
                          id={doc.id} onOpen={setPackReview} />}
                        <button
                          type="button"
                          disabled={loadingDoc || tagPending}
                          onClick={() => {
                            void openExistingDoc(activeTab === "roles" ? "role" : "policy", doc.id);
                          }}
                          className="rounded border border-border px-2 py-0.5 text-[11px] hover:bg-page disabled:opacity-50"
                        >
                          Edit
                        </button>
                      </div>
                    </div>
                    <div className="mt-1.5">
                      <ChipList items={activeTab === "roles" ? tagsForRole(doc) : policy?.tags ?? doc.tags ?? []} limit={4} />
                    </div>
                    {policy?.description && <p className="mt-2 text-secondary">{policy.description}</p>}
                    {activeTab === "policies" && <PolicyAssignments map={organizationMap} id={doc.id} />}
                  </div>;
                })}
              </div>
            )}
            {canTransferPacks && activeTab === "workflows" && groups && groups.length > 0 && (
              <section className="space-y-2 border-t border-border pt-4">
                <h3 className="text-sm font-semibold">Teams</h3>
                {groups.map(team => (
                  <div key={team.id} className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-border bg-surface p-3 text-xs">
                    <span className="font-semibold text-fg">{team.name}</span>
                    <ExportPackButton kind="team" id={team.id} name={team.name} onOpen={setPackReview} />
                  </div>
                ))}
              </section>
            )}
            {map && activeTab === "roles" && availableToAssign.length > 0 && (
              <div className="mt-4 border-t border-border pt-4">
                <h3 className="text-sm font-semibold">Unassigned roles</h3>
                <p className="my-2 text-xs text-secondary">These roles are available for workflow steps. Teams with fixed membership require a roster update first.</p>
                <ChipList items={availableToAssign.map(role => role.id)} limit={availableToAssign.length} />
              </div>
            )}
          </section>

          <section ref={editor} tabIndex={-1} aria-label="Proposal editor" onChangeCapture={() => {
            editorVersion.current += 1;
            if (editorKind === "workflow") setPreviewError(null);
          }}
            className="min-w-0 scroll-mt-20 space-y-4 rounded-control border border-border bg-surface p-4 lg:col-span-7">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-sm font-semibold">
                <FileText size={15} />
                Proposal Editor ({editorKind})
              </h2>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={busy || !canSubmit}
                  onClick={handlePreview}
                  className="rounded-control border border-border bg-page px-3 py-1.5 text-xs font-medium hover:bg-surface disabled:opacity-50"
                >
                  Preview Dry-Run
                </button>
                <button
                  type="button"
                  disabled={busy || !canSubmit || (editorKind === "workflow" && !workflowChecked)}
                  onClick={handleStage}
                  className="rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
                >
                  Stage Proposal
                </button>
              </div>
            </div>

            {edited && authoringEnabled && <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              {draftStored
                ? <p className="text-secondary">Unsaved edits are kept in this browser until you stage or discard them.
                  {Object.keys(workflowSections).length > 0 && " Some advanced workflow settings are not applied to the Markdown yet."}
                  {visualEdits && !visualOpen && " Choose Edit visually to finish changes that are not in the Markdown yet."}</p>
                : <p role="alert" className="font-semibold text-warn">This browser cannot save your edits. Stage or copy them before you reload, close this tab or switch organization.</p>}
              <button type="button" disabled={busy} onClick={discardEdits}
                className="rr-focus min-h-10 font-semibold text-accent-mid hover:underline disabled:opacity-50">Discard edits</button>
            </div>}
            {session.published && catalogReady && <OpenDocumentDrafts ref={draftChoice} drafts={savedDrafts.filter(isOpenDocument)}
              published={session.published} disabled={busy} onRestore={restoreDraft} onDiscard={discardDraft}
              markdownOf={draft => draft.fields.markdown ??
                starterTemplate(draft.kind, draft.fields.targetId, defaults, draft.fields.workflowMode)} />}

            {targetOutsideTeam ? (
              <p role="alert" className="text-sm text-warn">This ID belongs to an existing definition outside the selected team. Choose an unused ID or switch to the organization view.</p>
            ) : newWorkflowIdTaken ? (
              <p role="alert" className="text-sm text-warn">That ID is already in use. Choose a new ID or open the existing definition from its list.</p>
            ) : catalogReady && editorKind === "workflow" && !canDraftWorkflow ? (
              <p role="status" className="text-sm text-secondary">A workflow needs at least one active role. {map ? "Switch to the organization view to create and promote a role." : "Create and stage a role from the Roles tab first."}</p>
            ) : null}

            {shadowAvailable && (
              <div className="flex flex-wrap items-center gap-3 rounded-lg border border-accent/20 bg-accent-tint p-3">
                <MessagesSquare className="text-accent" size={21} aria-hidden />
                <div className="min-w-40 flex-1">
                  <h3 className="text-sm font-semibold text-accent-mid">Shadowing</h3>
                  <p className="mt-0.5 text-xs leading-5 text-secondary">
                    Show how you’d handle a judgment call. Review each preference before it goes into this {editorKind}.
                  </p>
                </div>
                <button type="button" disabled={busy || !targetId.trim() || !artifactMd.trim()}
                  onClick={() => shadowKind && setShadow({kind: shadowKind, id: targetId.trim(), markdown: artifactMd})}
                  className="rounded-control border border-accent/30 bg-surface px-3 py-2 text-xs font-semibold text-accent-mid hover:border-accent disabled:opacity-50">
                  Start shadowing
                </button>
                {undoShadow && undoShadow.after === artifactMd && (
                  <div className="flex w-full flex-wrap items-center justify-between gap-2 border-t border-accent/15 pt-2 text-xs">
                    <span role="status">Preferences added to this draft. Nothing has been staged.</span>
                    <button type="button" disabled={busy} onClick={() => {
                      editorVersion.current += 1;
                      setArtifactMd(undoShadow.before);
                      setUndoShadow(null);
                      setPreview(null);
                    }} className="inline-flex items-center gap-1 font-semibold text-accent-mid hover:underline">
                      <Undo2 size={14} aria-hidden /> Undo
                    </button>
                  </div>
                )}
              </div>
            )}
            {shadow && showShadow && (
              <ShadowInterview
                organization={organization} kind={shadow.kind} targetId={shadow.id} markdown={shadow.markdown}
                initialBrief={/^(?:Author |Edit |Drafted )/.test(summary) ? "" : summary.slice(0, 500)}
                connections={connections} onClose={closeShadow} onApply={addPreferences}
              />
            )}

            <div className="grid gap-3 md:grid-cols-2">
              <label className="flex flex-col gap-1 text-xs">
                <span className="font-medium text-secondary">Target ID{editorKind === "workflow" ? " (required)" : ""}</span>
                <input
                  type="text"
                  value={targetId}
                  disabled={busy || (editorKind === "workflow" && workflowIdLocked)}
                  required={editorKind === "workflow"}
                  aria-describedby={editorKind === "workflow" ? "studio-workflow-id-help" : undefined}
                  aria-invalid={editorKind === "workflow" && ((Boolean(scopedTarget) && !workflowIdValid) || newWorkflowIdTaken || targetOutsideTeam)}
                  onChange={(e) => {
                    const id = e.target.value;
                    if (editorKind !== "workflow" && draftMarkdown === undefined && !/^[a-z0-9-]*$/.test(id)) setArtifactMd(artifactMd);
                    if (editorKind === "role" && !definitionPath && draftMarkdown && /^[a-z0-9-]*$/.test(id)) {
                      setArtifactMd(retargetTaggedStarter(draftMarkdown,
                        starterTemplate("role", targetId, defaults), starterTemplate("role", id, defaults)));
                    }
                    setDefinitionPath(undefined);
                    setTargetId(id);
                    setPreview(null);
                    setUndoShadow(null);
                  }}
                  className="rounded-control border border-border bg-page px-2.5 py-1.5 font-mono text-sm"
                />
                {editorKind === "workflow" && <span id="studio-workflow-id-help" className={scopedTarget && !workflowIdValid ? "text-warn" : "text-secondary"}>
                  {workflowIdHelp}
                </span>}
              </label>
              <label className="flex flex-col gap-1 text-xs">
                <span className="font-medium text-secondary">Summary</span>
                <input
                  type="text"
                  value={summary}
                  disabled={busy}
                  onChange={(e) => setSummary(e.target.value)}
                  placeholder="Short description of this change"
                  className="rounded-control border border-border bg-page px-2.5 py-1.5 text-sm"
                />
              </label>
            </div>

            {editorKind === "workflow" && newWorkflow && <fieldset disabled={busy || draftMarkdown !== undefined} className="rounded-lg border border-border p-3">
              <legend className="px-1 text-xs font-semibold">Execution mode (required)</legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {(["session", "managed"] as const).map(mode => <label key={mode}
                  className={`flex cursor-pointer items-start gap-2 rounded-control border p-2.5 ${workflowMode === mode ? "border-accent bg-accent-tint" : "border-border bg-page"}`}>
                  <input type="radio" name="workflow-mode" value={mode} required checked={workflowMode === mode} className="mt-0.5"
                    onChange={() => {
                      setWorkflowMode(mode);
                      setPreview(null);
                      setPreviewError(null);
                    }} />
                  <span>
                    <span className="block text-xs font-semibold">{workflowModes[mode].label}</span>
                    <span className="mt-1 block text-xs text-secondary">{workflowModes[mode].description}</span>
                  </span>
                </label>)}
              </div>
              {draftMarkdown !== undefined && <p className="mt-2 text-xs text-secondary">Execution mode is fixed after you edit the draft.</p>}
            </fieldset>}

            {editorKind === "workflow" && !newWorkflow && (checkedMode || managedSource) && <p className="text-xs text-secondary">
              <strong>{workflowModes[checkedMode ?? "managed"].label}.</strong> {workflowModes[checkedMode ?? "managed"].description}
            </p>}

            {editorKind === "policy" ? (
              <RoleMultiSelect
                value={attachRolesRaw
                  .split(",")
                  .map((s) => s.trim())
                  .filter(Boolean)}
                onChange={(next) => {
                  editorVersion.current += 1;
                  setAttachRolesRaw(next.join(", "));
                }}
                availableRoles={scopedDefinitions(roles, activeRoles).map((r) => ({
                  id: r.id, title: definitionName("role", r.id),
                }))}
                scoped={Boolean(map)}
              />
            ) : null}

            {visualAvailable && <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-page p-3">
              <div className="min-w-36 flex-1">
                <h3 className="font-semibold">{workflowChecked ? "Workflow checked" : "Visual editor"}</h3>
                <p className="mt-1 text-xs text-secondary">{workflowChecked
                  ? "Review the results below. Stage Proposal saves a draft for approval."
                  : workflowMode === "session" || !managedSource ? "Set the session role order. Check your changes before staging."
                    : "Edit handoffs, message permissions and retries. Check your changes before staging."}</p>
              </div>
              <button type="button" disabled={busy} onClick={() => setVisualOpen(true)}
                className="rr-focus inline-flex items-center gap-2 rounded-control border border-border bg-surface px-3 py-2 text-xs font-semibold text-accent-mid">
                <GitBranch size={15} />Edit visually
              </button>
            </div>}

            {editorKind === "workflow" && newWorkflow && workflowMode === "session" && draftMarkdown === undefined && workflowReady &&
              <p className="text-xs text-secondary">Use Edit visually to add roles and check their order before staging.</p>}

            {visualAvailable && managedSource && (
              <details className="space-y-3">
                <summary className="cursor-pointer text-xs font-semibold">Advanced workflow settings</summary>
              <WorkflowFields
                markdown={artifactMd}
                edits={workflowSections}
                onEdit={setWorkflowSections}
                disabled={busy}
                onChange={(next) => {
                  editorVersion.current += 1;
                  setArtifactMd(next);
                  setWorkflowIdLocked(true);
                  setPreview(null);
                  setPreviewError(null);
                }}
              />
              </details>
            )}

            {editorKind === "role" && showRoleTags && !targetOutsideTeam && <RoleTagEditor
              key={targetId} organization={organization} markdown={artifactMd} disabled={busy}
              available={[...roles.flatMap(tagsForRole), ...policies.flatMap(policy => policy.tags ?? [])]}
              onPending={setTagPending}
              onChange={next => {
                editorVersion.current += 1;
                setArtifactMd(!definitionPath && next === starterTemplate("role", targetId, defaults) ? undefined : next);
                setUndoShadow(null);
                setPreview(null);
                setPreviewError(null);
              }} />}
            {(editorKind !== "workflow" || !newWorkflow || workflowMode) && <label className="flex flex-col gap-1 text-xs">
              <span className="font-medium text-secondary">Artifact Markdown (YAML frontmatter + body)</span>
              <textarea
                rows={12}
                value={artifactMd}
                disabled={busy || (editorKind === "workflow" && newWorkflow && !workflowReady)}
                onChange={(e) => {
                  setArtifactMd(e.target.value);
                  if (editorKind === "workflow" && workflowReady && !targetOutsideTeam) setWorkflowIdLocked(true);
                  setUndoShadow(null);
                  setPreview(null);
                }}
                className="rounded-control border border-border bg-page p-2.5 font-mono text-xs"
              />
            </label>}

            {chatPolicy ? (
              <p className="text-xs text-secondary">Existing evaluation coverage stays in place for this chat policy.</p>
            ) : (
            <label className="flex flex-col gap-1 text-xs">
              <span className="font-medium text-secondary">Optional Sidecar Eval YAML (evals/roles/&lt;id&gt;.yaml)</span>
              <textarea
                rows={4}
                value={evalYaml}
                disabled={busy}
                onChange={(e) => { setEvalYaml(e.target.value); setPreview(null); }}
                placeholder="cases: ..."
                className="rounded-control border border-border bg-page p-2.5 font-mono text-xs"
              />
            </label>
            )}

            {preview && (editorKind !== "workflow" || workflowChecked) ? (
              <div className="space-y-3 rounded-control border border-border bg-page p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="flex items-center gap-2 font-semibold"><RecordType kind="check" compact /> Test preview</span>
                  <span className="num">{preview.dry_run_summary.before_passed} of {preview.dry_run_summary.before_total} passed before · {preview.dry_run_summary.after_passed} of {preview.dry_run_summary.after_total} passed after</span>
                </div>
                <div className="grid gap-2 sm:grid-cols-2"><div className="rounded-lg border border-border bg-surface p-3"><p className="font-semibold text-pass">Newly passing checks · {preview.dry_run_summary.newly_passing.length}</p>{preview.dry_run_summary.newly_passing.length ? <ChipList items={preview.dry_run_summary.newly_passing} limit={20} /> : <p className="mt-1 text-secondary">None reported</p>}</div><div className="rounded-lg border border-border bg-surface p-3"><p className="font-semibold text-fail">Newly failing checks · {preview.dry_run_summary.newly_failing.length}</p>{preview.dry_run_summary.newly_failing.length ? <ChipList items={preview.dry_run_summary.newly_failing} limit={20} /> : <p className="mt-1 text-secondary">None reported</p>}</div></div>
                {preview.warnings.length > 0 ? (
                  <div className="rounded border border-warn/40 bg-warn-tint p-2 text-warn">
                    <p className="font-semibold">{preview.security_weakening_detected ? "Security weakening detected" : "Policy warnings"}</p>
                    <ul className="mt-1 list-disc pl-4">
                      {preview.warnings.map((w, i) => (
                        <li key={i}>{w}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                <details><summary className="cursor-pointer font-semibold">Technical diff and source</summary>{Object.entries(preview.diffs).map(([file, diff]) => (
                  <div key={file} className="mt-2"><p className="mb-1 font-mono text-[11px] text-muted">{file}</p><pre className="max-h-48 overflow-auto rounded border border-border bg-surface p-2 font-mono text-[11px]">{diff}</pre></div>
                ))}</details>
              </div>
            ) : previewError ? <p role="alert" className="rounded-xl border border-fail/30 bg-fail-tint p-3 text-sm text-fail">{previewError}</p> : <p role="status" className="rounded-xl border border-dashed border-border bg-surface p-3 text-sm text-secondary">No preview results yet. Generate a preview to inspect test changes; this does not stage or promote the proposal.</p>}
          </section>
        </div>
        </>
      )}

      {bulkMetadata && <Drawer open onClose={() => setBulkMetadata(false)} title="Bulk edit policy metadata">
        <BulkPolicyMetadataEditor organization={organization}
          policies={policies.map(doc => {
            const card = policyCards.get(doc.id);
            return { id: doc.id, metadata: {
              title: card?.name ?? "", description: card?.description ?? "", tags: card?.tags ?? doc.tags ?? [],
            } };
          })}
          onClose={() => setBulkMetadata(false)}
          onStaged={ids => {
            setBulkMetadata(false);
            setBanner(`Staged ${ids.length} metadata ${ids.length === 1 ? "proposal" : "proposals"} for review.`);
            setTab("proposals");
          }} />
      </Drawer>}

      {bulkReview && <BulkProposalDrawer {...bulkReview} organization={organization} organizationId={organizationId}
        nameOf={proposalTitle} recordName={proposalRecordName}
        onChanged={() => void Promise.all([refreshCatalog(), refreshProposals()])}
        onOpen={id => {
          setBulkReview(null);
          void handleOpenProposal(id);
        }}
        onClose={() => setBulkReview(null)} />}

      <Drawer
        open={selectedProposalId !== null}
        onClose={closeProposal}
        title={proposalHeader ? proposalTitle(proposalHeader) : "Proposal details"}
        subtitle={proposalHeader ? `${proposalHeader.author || "Author unavailable"} · ${proposalHeader.updated_at}` : undefined}
        headerActions={
          proposalHeader ? <StatusBadge status={proposalHeader.status} /> : undefined
        }
      >
        {!proposalDetail ? (
          proposalError ? <div role="alert" className="space-y-3 text-sm">
            <p>Could not load this proposal. {proposalError}</p>
            <button className="rr-focus font-semibold underline" type="button" disabled={busy}
              onClick={() => selectedProposalId && void handleOpenProposal(selectedProposalId)}>Retry proposal</button>
          </div> : <div className="space-y-3 text-sm">
            {proposalHeader && <>
              <RecordType kind={proposalHeader.kind} />
              <p className="whitespace-pre-wrap break-words">{proposalHeader.summary}</p>
            </>}
            <p role="status" className="text-muted">Checking the live definition and preparing the review...</p>
          </div>
        ) : (
          <div className="space-y-5 text-sm">
            <section className={`rounded-xl border border-border border-l-4 border-l-[var(--rr-edge)] bg-surface p-4 ${typeClass("proposal")}`}>
              <div className="flex flex-wrap items-center justify-between gap-3"><RecordType kind="proposal" /><StatusBadge status={proposalDetail.proposal.status} /></div>
              <p className="mt-3 text-sm leading-6">This is a {proposalDetail.proposal.status === "staged" ? "staged proposal" : proposalDetail.proposal.status === "promoted" ? "promoted change" : "proposal record"}. A preview describes test results; staging records a proposal; promotion applies a change. Release approval is a separate decision and is not shown as granted here.</p>
              <div className="mt-3 flex flex-wrap items-center gap-2"><span className="text-xs text-muted">Affected record</span><RecordType kind={proposalDetail.proposal.kind} compact /><span className="break-all text-sm">{proposalRecordName(proposalDetail.proposal.kind, proposalDetail.proposal.target_id)}</span></div>
              <details className="mt-3 rounded-lg border border-border p-3"><summary className="cursor-pointer text-xs font-semibold">Technical identifiers and source</summary><dl className="mt-2 grid gap-1 text-xs"><dt className="text-muted">Proposal reference</dt><dd className="num break-all">{proposalDetail.proposal.id}</dd><dt className="mt-1 text-muted">Affected record reference</dt><dd className="num break-all">{proposalDetail.proposal.target_id}</dd><dt className="mt-1 text-muted">Source path</dt><dd className="num break-all">{proposalDetail.proposal.target_relpath}</dd></dl></details>
            </section>

            {proposalDetail.order && <section className="space-y-1 rounded-control border border-border bg-surface p-4">
              <h3 className="font-semibold">Number {proposalDetail.order.position} of {proposalDetail.order.total} to approve</h3>
              {orderBlock ? <p className="text-warn">{orderBlock}</p>
                : <p className="text-secondary">Everything this change needs is live.</p>}
              {proposalDetail.order.waiting_on.map(item => <button key={item.id} type="button"
                className="rr-focus mr-3 min-h-10 font-semibold text-accent-mid underline" onClick={() => void handleOpenProposal(item.id)}>
                Open {proposalRecordName(item.kind as ArtifactKind, item.target_id)}</button>)}
            </section>}

            {checksProposalRuns && <section className="space-y-3 rounded-control border border-border bg-surface p-4">
              <RunCheckHeader title="Managed runs blocking promotion" subject="blockers" checking={proposalRuns.checking}
                disabled={busy || proposalRuns.verifying || Boolean(proposalRuns.mutation)} refresh={proposalRuns.refresh} />
              <RunCheckStatus controls={proposalRuns} subject="blockers" />
              {proposalRuns.error && <p className="text-secondary">
                Refresh blockers to verify whether promotion can proceed.
              </p>}
              {blockersClear && <p role="status" className="text-secondary">No managed runs are blocking this proposal.</p>}
              {proposalRuns.openSessions > 0 && <p className="text-secondary">
                {proposalRuns.openSessions === 1 ? "1 open session keeps" : `${proposalRuns.openSessions} open sessions keep`} the current version. New work uses the change.
              </p>}
              {proposalDetail.proposal.kind === "role" && Boolean(proposalRuns.runs?.length) &&
                <div className="space-y-2 rounded-control bg-warn-tint p-3">
                  <p>Changing this role now would stop managed runs that depend on its current definition.
                    Keep the proposal staged and return to Organization proposals when the work finishes.</p>
                  <button type="button" disabled={busy} className="rr-focus min-h-10 rounded-control border border-border bg-surface px-3 font-medium"
                    onClick={closeProposal}>Keep draft</button>
                </div>}
              {visibleBlockers.length > 0 && <p className="text-secondary">
                Finish or cancel these runs before promoting the change.
              </p>}
              {visibleBlockers.map(run => <RunControlCard key={run.run_id + ":" + run.version} run={run} organization={organizationId}
                workflowLabel={definitionName("workflow", run.workflow_id)} teamLabel={run.team_id ?
                  groups?.find(team => team.id === run.team_id)?.name ?? run.team_id : "No team recorded"}
                disabled={busy || proposalRuns.verifying || Boolean(proposalRuns.mutation)}
                cancelling={proposalRuns.mutation === run.run_id}
                onCancel={() => void proposalRuns.cancel(run)} />)}
              {proposalRuns.runs && visibleBlockers.length < proposalRuns.runs.length && <p className="text-secondary">
                <Link to={"/studio?" + new URLSearchParams({ tab: "proposals", proposal: proposalDetail.proposal.id })}
                  className="rr-focus font-semibold text-accent-mid underline">Review blockers in All teams</Link>
              </p>}
            </section>}

            {feedbackScope && (
              <section className="space-y-3 rounded-control border border-border bg-page p-3">
                <h3 className="font-semibold">Role feedback from chat</h3>
                <p>Submitted for {proposalRecordName("role", feedbackScope.role_id)}.</p>
                {feedbackScope.workflows.length > 0 && <p className="text-secondary">Affected workflows{" · "}
                  {feedbackScope.workflows.map(id => proposalRecordName("workflow", id)).join(", ")}</p>}
                {proposalDetail.proposal.status === "staged" && proposalDetail.shared_policy && canManageDocuments && (
                  <div className="space-y-2 rounded-control border border-border bg-surface p-3">
                    <p><strong>{proposalDefinitionName("policy", proposalDetail.shared_policy.id, proposalDetail.shared_policy.title)}</strong> already covers this rule.
                      Stage a change to share that policy with the requested role.</p>
                    <button type="button" disabled={busy || metadataDirty || !proposalDetail.feedback_review_revision}
                      className="rr-focus rounded-control border border-border px-3 py-1.5 text-xs font-medium disabled:opacity-50"
                      onClick={() => void handleStageSharedAssignment()}>Stage shared assignment</button>
                  </div>
                )}
                {proposalDetail.proposal.status === "staged" && proposalDetail.feedback_metadata && canManageDocuments &&
                  <div className="space-y-2 rounded-control border border-border bg-surface p-3">
                    <h4 className="font-semibold">Policy metadata</h4>
                    <PolicyMetadataFields draft={feedbackDraft} onChange={setFeedbackDraft} disabled={busy} />
                    <button type="button" disabled={busy || !metadataDirty || !proposalDetail.feedback_review_revision}
                      className="rr-focus rounded-control border border-border px-3 py-1.5 text-xs font-medium disabled:opacity-50"
                      onClick={() => void handleSaveFeedbackMetadata()}>Save metadata for review</button>
                  </div>}
              </section>
            )}
            {managerScope && <dl className="rounded-control border border-border bg-page p-3">
              <dt className="text-sm font-semibold">Proposing team</dt>
              <dd className="mt-1 text-xs text-secondary">{assignment?.proposingTeamName ??
                (groups?.find(team => team.id === managerScope.team_id)?.name || managerScope.team_id)}</dd>
            </dl>}
            {proposalDetail.proposal.kind === "policy" && proposalDetail.proposal.attach_roles.length > 0 &&
              <p className="text-sm"><strong>Attach to</strong>{" · "}{proposalDetail.proposal.attach_roles.map(id =>
                proposalRecordName("role", id)).join(", ")}</p>}

            {managerScope && workflowProposal && assignment && (
              <section className="space-y-2 rounded-control border border-border bg-page p-3">
                <h3 className="text-sm font-semibold">Workflow teams</h3>
                <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
                  <dt className="font-medium">Current teams</dt>
                  <dd className="text-secondary">{linked.map(team => team.name).join(", ") ||
                    (groups ? "Unassigned" : "Team assignments unavailable")}</dd>
                  {workflowProposal.status === "staged" && <>
                    <dt className="font-medium">After approval</dt>
                    <dd className="text-secondary">{assignment.afterApproval.join(", ") ||
                      (groups ? "Unassigned" : "Team assignments unavailable")}</dd>
                  </>}
                </dl>
                {assignment.manualTeam && <>
                  <p className="text-xs text-secondary">Add this live workflow to {assignment.manualTeam.name}.</p>
                  <button type="button" disabled={busy} onClick={handlePromote}
                    className="rr-focus rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">
                    Add to team
                  </button>
                </>}
                {teamError && <p role="alert" className="text-xs text-fail">{teamError}</p>}
              </section>
            )}

            {workflowProposal && !managerScope && workflowProposal.status !== "discarded" && (
              <section className="space-y-2 rounded-control border border-border bg-page p-3">
                <h3 className="text-sm font-semibold">Workflow teams</h3>
                <p className="text-xs text-secondary">{linked.length
                  ? "Assigned to " + linked.map(team => team.name).join(", ")
                  : "This workflow has no team yet. You can find live workflows under All teams."}</p>
                {choices.length > 0 && (
                  <>
                    <label className="grid gap-1 text-xs font-medium">
                      {workflowProposal.status === "staged" ? "Add to team on promotion" : "Add live workflow to team"}
                      <select aria-label="Workflow team" disabled={busy} value={destination?.id ?? ""}
                        className="rounded-control border border-border bg-surface px-2 py-2 text-sm"
                        onChange={event => setTeamChoice(event.target.value)}>
                        <option value="">{linked.length ? "Keep current teams" : "Organization only"}</option>
                        {choices.map(team => <option key={team.id} value={team.id}>{team.name}</option>)}
                      </select>
                    </label>
                    {destination && <p className="text-xs text-secondary">The team will include the workflow’s roles. Its default workflow will stay the same.</p>}
                    {workflowProposal.status === "promoted" && (
                      <button type="button" disabled={busy || !destination} onClick={handlePromote}
                        className="rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">
                        Add to team
                      </button>
                    )}
                  </>
                )}
                {teamError && <p role="alert" className="text-xs text-fail">{teamError}</p>}
              </section>
            )}

            {drySummary ? (
              <section className="rounded-control border border-border bg-page p-3 text-xs">
                <div className="flex items-center gap-2"><RecordType kind="check" compact /><h3 className="font-semibold text-fg">Preview test results</h3></div>
                <div className="mt-2 grid grid-cols-2 gap-2">
                  <div>
                    <span className="text-muted">Before:</span>{" "}
                    <span className="num font-medium">
                      {drySummary.before_passed}/{drySummary.before_total}
                    </span>
                  </div>
                  <div>
                    <span className="text-muted">After:</span>{" "}
                    <span className="num font-medium">
                      {drySummary.after_passed}/{drySummary.after_total}
                    </span>
                  </div>
                </div>
                {drySummary.newly_passing.length > 0 ? (
                  <div className="mt-2">
                    <span className="font-medium text-pass">Newly passing checks ({drySummary.newly_passing.length}):</span>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      <ChipList items={drySummary.newly_passing} limit={5} />
                    </div>
                  </div>
                ) : null}
                {drySummary.newly_failing.length > 0 ? (
                  <div className="mt-2">
                    <span className="font-medium text-fail">Newly failing checks ({drySummary.newly_failing.length}):</span>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      <ChipList items={drySummary.newly_failing} limit={5} />
                    </div>
                  </div>
                ) : null}
                {drySummary.affected_roles.length > 0 ? (
                  <div className="mt-2">
                    <span className="text-muted">Affected roles:</span>
                    <div className="mt-1">
                      <ChipList items={drySummary.affected_roles.map(id => proposalRecordName("role", id))} limit={6} />
                    </div>
                  </div>
                ) : null}
              </section>
            ) : null}

            {weakeningDetected ? (
              <section className="rounded-control border border-warn/40 bg-warn-tint p-3 text-xs text-warn">
                <div className="flex items-center gap-1.5 font-semibold">
                  <AlertTriangle size={14} />
                  Anti-weakening Guard Triggered
                </div>
                <ul className="mt-1.5 list-disc pl-4">
                  {warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
                {proposalDetail.proposal.status === "staged" && !ownerReview ? (
                  <label className="mt-2.5 flex items-center gap-2 font-medium text-fg">
                    <input
                      type="checkbox"
                      checked={confirmWeakening}
                      onChange={(e) => setConfirmWeakening(e.target.checked)}
                    />
                    I explicitly confirm weakening security requirements on promote
                  </label>
                ) : null}
              </section>
            ) : null}

            {!weakeningDetected && warnings.length > 0 && (
              <ul className="list-disc space-y-1 rounded-control border border-warn/40 bg-warn-tint py-3 pl-8 pr-3 text-xs text-warn">
                {warnings.map((warning, index) => <li key={index}>{warning}</li>)}
              </ul>
            )}
            {reviewError && <p role="alert" className="text-fail">{reviewError}</p>}
            {reviewActionError && <p role="alert" className="text-fail">{reviewActionError}</p>}
            {reviewNotice && <p role="status" className="text-pass">{reviewNotice}</p>}

            <section className="space-y-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Unified Diff</h3>
              {proposalDetail.diffs && Object.keys(proposalDetail.diffs).length > 0 ? (
                Object.entries(proposalDetail.diffs).map(([file, diff]) => (
                  <div key={file}>
                    <p className="mb-1 font-mono text-[11px] text-muted">{file}</p>
                    <pre className="max-h-60 overflow-auto rounded-control border border-border bg-page p-2.5 font-mono text-[11px]">
                      {diff}
                    </pre>
                  </div>
                ))
              ) : (
                <p className="text-xs text-muted">No diff against current live files.</p>
              )}
            </section>

            {proposalDetail.proposal.status === "staged" && !ownerReview ? (
              <section className="space-y-2 rounded-control border border-border bg-page p-3">
                <h3 className="flex items-center gap-1.5 text-xs font-semibold">
                  <Sparkles size={13} className="text-accent-mid" />
                  Refine with Agent
                </h3>
                <fieldset disabled={pendingJob === "refine"} aria-busy={pendingJob === "refine"}
                  className="min-w-0 space-y-2 disabled:opacity-50">
                  <textarea
                    aria-label="Refinement feedback"
                    rows={2}
                    value={refineFeedback}
                    onChange={(e) => setRefineFeedback(e.target.value)}
                    placeholder="Describe refinements for the agent..."
                    className="w-full rounded-control border border-border bg-surface p-2 text-xs"
                  />
                  <ModelPicker setup={connections} legacy={legacyModels} value={refineSelection.value}
                    onChange={value => { setRefineModel(value); setRefineError(null); }}
                    disabled={busy} unavailable={refineSelection.unavailable} failed={refineFailed && Boolean(refineError)} label="Refinement model" />
                  {refinePayload && !refineSelection.configured?.local && <p className="text-xs text-secondary">
                    {refineSelection.model?.provider === "claude-code" ? "The prompt includes your proposed changes and feedback."
                      : <>Refining sends the staged proposal and your feedback to {refineSelection.model ? sourceLabel(refineSelection.model) : refineSelection.configured?.label}.</>}
                  </p>}
                  <button
                    type="button"
                    disabled={busy || Boolean(refinement) || !refineFeedback.trim() || !refinePayload || Boolean(refineSelection.model && connections.busy)}
                    onClick={handleRefineProposal}
                    className="inline-flex items-center gap-1 rounded-control border border-accent bg-accent-tint px-2.5 py-1 text-xs font-medium text-accent-mid disabled:opacity-50"
                  >
                    <Sparkles size={12} />
                    {pendingJob === "refine" ? "Refining…" : refineSelection.model?.provider === "claude-code" ? "Ask Claude" : "Generate refinement"}
                  </button>
                </fieldset>
                {pendingJob === "refine" && <JobStatus>Generating a refinement…</JobStatus>}
                {refinement && <div className="space-y-2 rounded-control border border-border bg-surface p-3 text-xs">
                  <p className="font-semibold">Suggested refinement · {refinement.source ? sourceLabel(refinement.source) : refinement.provider}</p>
                  {refinement.summary && <p>{refinement.summary}</p>}
                  <details>
                    <summary className="rr-focus cursor-pointer">Read suggested instructions</summary>
                    <pre className="mt-2 max-h-60 overflow-auto whitespace-pre-wrap break-words">{refinement.artifact_markdown}</pre>
                    {refinement.eval_yaml && <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-words">{refinement.eval_yaml}</pre>}
                    {refinement.attach_roles.length > 0 && <p className="mt-2">Attached roles · {refinement.attach_roles.join(", ")}</p>}
                  </details>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className="rr-focus rounded-control border border-border px-2.5 py-1" disabled={busy}
                      onClick={() => setRefinement(null)}>Discard suggestion</button>
                    <button type="button" className="rr-focus rounded-control bg-accent px-2.5 py-1 text-white disabled:opacity-50" disabled={busy}
                      onClick={() => void acceptRefinement()}>Accept and re-stage</button>
                  </div>
                </div>}
                {refineError && <ErrorBanner message={refineError} title="Refinement error" />}
              </section>
            ) : null}

            <ErrorBanner message={promotionError} title="Promotion error" />
            {proposalDetail.proposal.status === "staged" && (!ownerReview || canManageDocuments) ? (
              <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-4">
                <button type="button" disabled={busy || Boolean(refinement) || Boolean(refineFeedback.trim())}
                  title={refinement || refineFeedback.trim() ? "Refreshing would clear your refinement" : undefined}
                  className="rr-focus rounded-control border border-border px-3 py-1.5 text-xs font-medium disabled:opacity-50"
                  onClick={() => void handleOpenProposal(proposalDetail.proposal.id)}>Refresh review</button>
                <button
                  type="button"
                  disabled={busy || Boolean(proposalRuns.mutation)}
                  onClick={handleDiscard}
                  className="inline-flex items-center gap-1 rounded-control border border-fail/40 bg-fail-tint px-3 py-1.5 text-xs font-medium text-fail disabled:opacity-50"
                >
                  <XCircle size={14} />
                  Discard
                </button>
                <button
                  type="button"
                  disabled={busy || !blockersClear || Boolean(orderBlock) || Boolean(proposalDetail.restore_outdated) || (ownerReview ? !ownerCanApprove : weakeningDetected && !confirmWeakening)}
                  onClick={handlePromote}
                  className="inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
                >
                  <CheckCircle2 size={14} />
                  {ownerReview ? "Approve and publish" : workflowProposal && destination
                    ? `Promote to Live and add to ${destination.name}` : "Promote to Live"}
                </button>
              </div>
            ) : null}
          </div>
        )}
      </Drawer>
    </Page>
  );
}
