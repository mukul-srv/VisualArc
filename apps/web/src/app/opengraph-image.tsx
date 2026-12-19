import { ImageResponse } from "next/og";

export const alt = "Edifeye: floor plans to 3D building models in the browser";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpenGraphImage() {
  return new ImageResponse(
    (
      <div style={{ display: "flex", flexDirection: "column", justifyContent: "center", width: "100%", height: "100%", padding: 96, background: "#1d2230", color: "#f3efe7", fontFamily: "sans-serif" }}>
        <div style={{ fontSize: 30, letterSpacing: 6, color: "#d08a6f" }}>EDIFEYE</div>
        <div style={{ fontSize: 80, marginTop: 28, lineHeight: 1.08 }}>See your home before it&apos;s built.</div>
        <div style={{ fontSize: 34, marginTop: 32, opacity: 0.75 }}>Floor plans to 3D building models in the browser.</div>
      </div>
    ),
    size,
  );
}
