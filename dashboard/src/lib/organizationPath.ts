// A new organization has its own router basename and must get a fresh page.
export function organizationPath(next: string, pathname: string) {
  const section = pathname.split(/[/?#]/)[1];
  const pages = ["workflow", "traces", "agents", "evals", "correlation", "economics",
    "experiments", "knowledge", "studio", "settings", "projects"];
  return "/o/" + encodeURIComponent(next) + "/" + (pages.includes(section) ? section : "");
}
