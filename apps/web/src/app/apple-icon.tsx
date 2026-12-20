import { ImageResponse } from "next/og";

export const size = { width: 180, height: 180 };
export const contentType = "image/png";

export default function AppleIcon() {
  return new ImageResponse(
    <div style={{ display: "flex", alignItems: "center", justifyContent: "center", width: "100%", height: "100%", background: "#1d2230", color: "#d08a6f", fontSize: 120, fontFamily: "sans-serif", fontWeight: 700 }}>E</div>,
    size,
  );
}
