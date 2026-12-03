// Breadcrumb trail of the active tab: project, floor, selected room. Pure.
import { hrefs } from "./tabs";

export type CrumbInfo = {
  project: { id: string; name: string };
  floor?: { name: string; href?: string } | null; // no href: the floor is the current view, or the user may not open its plan
  room?: string | null; // only a selected room's own name
};
export type Crumb = { label: string; href?: string };

export function crumbTrail({ project, floor, room }: CrumbInfo): Crumb[] {
  return [{ label: project.name, href: hrefs.project(project.id) }, ...(floor ? [{ label: floor.name, href: floor.href }] : []), ...(room ? [{ label: room }] : [])];
}
