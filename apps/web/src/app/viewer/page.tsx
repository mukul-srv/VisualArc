import { ViewerClient } from "./ViewerClient";

// The viewer is client-only behind RequireAuth, so instant-navigation validation has nothing to render (same precedent as the /app marker pages).
export const instant = false;

export default function ViewerPage() {
  return <ViewerClient />;
}
