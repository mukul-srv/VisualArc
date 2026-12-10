"use client";

import type { ReactNode } from "react";
import { ThemeToggle } from "../ThemeToggle";
import Icon from "../Icon";
import { ShareLink } from "../ShareLink";
import Wordmark from "../Wordmark";
import { Pop } from "./Pop";

type Props = {
  standalone: boolean; // the standalone page: brand and theme live here (the shell has its own)
  name: string | null;
  info: ReactNode | null; // null until the model has loaded
  sub?: ReactNode; // quiet state line under the name: shared, past version, save, warnings
  shareProject: string | null; // owners only
  walking: boolean;
};

/** Top-left: brand and model name with a small info button. Top-right: Share and, on the standalone page, the theme. Nothing else. */
export function TopBar({ standalone, name, info, sub, shareProject, walking }: Props) {
  return (
    <div className="viewer-top" data-walking={walking || undefined}>
      <div className="viewer-id">
        <div className="viewer-id-row">
          {standalone && (
            // eslint-disable-next-line @next/next/no-html-link-for-pages -- the landing page is a separate document: load it whole
            <a href="/" aria-label="Edifeye home" className="viewer-brand">
              <Wordmark size="menu" />
            </a>
          )}
          <h1 className="viewer-name" data-testid="viewer-name">{name || "Model"}</h1>
          {info && (
            <Pop label="Model info" trigger={<Icon name="info" />} triggerProps={{ "data-variant": "ghost", "data-size": "s", className: "viewer-icon" }} panelRole="dialog" className="vp-info">
              {info}
            </Pop>
          )}
        </div>
        <div className="viewer-sub">{sub}</div>
      </div>
      <div className="viewer-actions">
        {shareProject && !walking && (
          <Pop
            label="Share"
            panelRole="dialog"
            align="end"
            lazy
            trigger={
              <>
                <Icon name="link" />
                <span className="viewer-action-label">Share</span>
              </>
            }
            triggerProps={{ "data-variant": "ghost", "data-size": "s", className: "viewer-share" }}
          >
            <ShareLink projectId={shareProject} />
          </Pop>
        )}
        {standalone && !walking && <ThemeToggle className="viewer-icon viewer-theme" />}
      </div>
    </div>
  );
}
