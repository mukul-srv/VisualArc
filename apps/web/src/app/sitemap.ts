import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/origin";

export default function sitemap(): MetadataRoute.Sitemap {
  return ["/", "/demo", "/supported", "/privacy", "/terms"].map((path) => ({ url: `${SITE_URL}${path}` }));
}
