import type { Metadata } from "next";

export const metadata: Metadata = { title: "Keyboard shortcuts" };

// Marker page: the shell renders from the layout, so there is nothing for instant-navigation validation to render here.
export const instant = false;

export default function Page() {
  return null;
}
