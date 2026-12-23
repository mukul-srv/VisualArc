import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/origin";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: { userAgent: "*", allow: ["/", "/demo", "/supported", "/privacy", "/terms", "/api/v1/projects/*/export/png"], disallow: ["/app", "/api"] },
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
