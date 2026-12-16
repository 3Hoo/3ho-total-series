"""Shared Floating Pipeline Dashboard UI for game-asset-pipeline HTML reports.

Provides the unified full-screen artist review shell, floating top/right stage tracker,
quick-jump dock, image zoom lightbox, and Live Viewport Hand-off banner used across
both `3d-pipeline` and `vfx-pipeline`.
"""

from __future__ import annotations

import html
from typing import Any


DASHBOARD_CSS = """
:root {
  --fp-bg: #0d0f14;
  --fp-surface: rgba(20, 24, 33, 0.92);
  --fp-border: #283044;
  --fp-text: #e6edf7;
  --fp-muted: #93a1b8;
  --fp-accent: #38bdf8;
  --fp-ok: #22c55e;
  --fp-warn: #f59e0b;
  --fp-err: #ef4444;
}
body {
  padding-top: 64px !important;
}
.fp-topbar {
  position: fixed;
  top: 0; left: 0; right: 0;
  height: 56px;
  z-index: 9990;
  background: var(--fp-surface);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--fp-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  color: var(--fp-text);
  box-shadow: 0 4px 20px rgba(0, 0, 0, 0.45);
}
.fp-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  font-weight: 700;
  font-size: 14px;
  letter-spacing: 0.02em;
}
.fp-pipeline-tag {
  background: rgba(56, 189, 248, 0.16);
  color: var(--fp-accent);
  border: 1px solid rgba(56, 189, 248, 0.4);
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
}
.fp-stepper {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-x: auto;
  max-width: 62vw;
  padding: 4px 0;
}
.fp-step {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 7px;
  font-size: 12px;
  font-weight: 600;
  text-decoration: none;
  color: var(--fp-muted);
  border: 1px solid transparent;
  background: rgba(255, 255, 255, 0.03);
  white-space: nowrap;
  transition: all 0.15s ease;
}
.fp-step:hover {
  color: var(--fp-text);
  border-color: var(--fp-border);
}
.fp-step.is-current {
  color: #fff;
  background: rgba(56, 189, 248, 0.2);
  border-color: var(--fp-accent);
  box-shadow: 0 0 12px rgba(56, 189, 248, 0.25);
}
.fp-step.is-approved {
  color: #bbf7d0;
  border-color: rgba(34, 197, 94, 0.35);
}
.fp-step.is-review {
  color: #fde68a;
  border-color: rgba(245, 158, 11, 0.45);
}
.fp-step.is-blocked {
  color: #fecaca;
  border-color: rgba(239, 68, 68, 0.45);
}
.fp-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--fp-muted);
}
.fp-step.is-current .fp-dot { background: var(--fp-accent); }
.fp-step.is-approved .fp-dot { background: var(--fp-ok); }
.fp-step.is-review .fp-dot { background: var(--fp-warn); }
.fp-step.is-blocked .fp-dot { background: var(--fp-err); }

.fp-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.fp-btn {
  background: rgba(255, 255, 255, 0.06);
  color: var(--fp-text);
  border: 1px solid var(--fp-border);
  border-radius: 6px;
  padding: 5px 10px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.fp-btn:hover {
  border-color: var(--fp-accent);
  color: #fff;
}
.fp-dock {
  position: fixed;
  top: 68px;
  right: 16px;
  width: 300px;
  max-height: calc(100vh - 88px);
  overflow-y: auto;
  z-index: 9985;
  background: var(--fp-surface);
  backdrop-filter: blur(12px);
  border: 1px solid var(--fp-border);
  border-radius: 12px;
  padding: 14px;
  color: var(--fp-text);
  font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.55);
  transition: transform 0.2s ease, opacity 0.2s ease;
}
.fp-dock.is-collapsed {
  transform: translateX(330px);
  opacity: 0;
  pointer-events: none;
}
.fp-dock h4 {
  margin: 0 0 8px 0;
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--fp-muted);
}
.fp-dock-section {
  margin-bottom: 14px;
  padding-bottom: 12px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.07);
}
.fp-dock-section:last-child {
  margin-bottom: 0;
  padding-bottom: 0;
  border-bottom: none;
}
.fp-viewport-callout {
  background: rgba(245, 158, 11, 0.12);
  border: 1px solid rgba(245, 158, 11, 0.45);
  border-radius: 8px;
  padding: 9px 11px;
  font-size: 12px;
  line-height: 1.45;
  color: #fde68a;
}
.fp-viewport-callout strong {
  display: block;
  color: #fbbf24;
  margin-bottom: 3px;
}
.fp-jump-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.fp-jump-link {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 5px 8px;
  border-radius: 6px;
  font-size: 12px;
  color: var(--fp-text);
  text-decoration: none;
  background: rgba(255, 255, 255, 0.03);
}
.fp-jump-link:hover {
  background: rgba(56, 189, 248, 0.14);
  color: #fff;
}
.fp-lightbox {
  position: fixed;
  inset: 0;
  z-index: 10000;
  background: rgba(5, 7, 11, 0.92);
  display: none;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  padding: 24px;
}
.fp-lightbox.is-open {
  display: flex;
}
.fp-lightbox img {
  max-width: 95vw;
  max-height: 86vh;
  object-fit: contain;
  border: 1px solid var(--fp-border);
  border-radius: 8px;
  background: #08090c;
}
.fp-lightbox-cap {
  margin-top: 10px;
  color: var(--fp-text);
  font-size: 13px;
  font-family: monospace;
}
"""

DASHBOARD_JS = """
(function() {
  const dock = document.getElementById('fp-floating-dock');
  const toggleBtn = document.getElementById('fp-dock-toggle');
  if (toggleBtn && dock) {
    toggleBtn.addEventListener('click', () => {
      dock.classList.toggle('is-collapsed');
    });
  }
  const lb = document.getElementById('fp-lightbox');
  const lbImg = document.getElementById('fp-lightbox-img');
  const lbCap = document.getElementById('fp-lightbox-cap');
  if (lb && lbImg) {
    document.addEventListener('click', (e) => {
      const img = e.target.closest('img');
      if (!img || img.id === 'fp-lightbox-img') return;
      const parentLink = img.closest('a');
      if (parentLink) e.preventDefault();
      lbImg.src = parentLink ? parentLink.href : img.src;
      lbCap.textContent = img.alt || img.title || lbImg.src;
      lb.classList.add('is-open');
    });
    lb.addEventListener('click', () => lb.classList.remove('is-open'));
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') lb.classList.remove('is-open');
    });
  }
})();
"""


def render_floating_dashboard(
    pipeline_name: str,
    asset_title: str,
    current_stage: str,
    stages: list[dict[str, Any]],
    quick_jumps: list[dict[str, str]] | None = None,
    viewport_notice: str = (
        "Static renders and channels are verified here. For real-time shading, "
        "lighting, skeletal deformation, or 60fps timing, inspect the live "
        "Blender or Unreal Engine viewport before final approval."
    ),
    extra_controls_html: str = "",
) -> str:
    """Render the shared top bar + right floating dock + image lightbox HTML/CSS/JS."""
    step_items = []
    for st in stages:
        sid = str(st.get("id", ""))
        label = html.escape(str(st.get("label", sid)))
        status = str(st.get("status", "pending")).lower()
        href = html.escape(str(st.get("href", "#")))
        cls = ["fp-step"]
        if sid == str(current_stage) or st.get("current"):
            cls.append("is-current")
        if status in ("approved", "pass", "ok", "done"):
            cls.append("is-approved")
        elif status in ("review", "in_review", "warn"):
            cls.append("is-review")
        elif status in ("blocked", "fail", "error"):
            cls.append("is-blocked")
        badge = html.escape(status.upper())
        step_items.append(
            f'<a href="{href}" class="{" ".join(cls)}" title="{label} ({badge})">'
            f'<span class="fp-dot"></span><span>{label}</span></a>'
        )

    jumps_html = ""
    if quick_jumps:
        links = []
        for q in quick_jumps:
            q_label = html.escape(q.get("label", ""))
            q_href = html.escape(q.get("href", "#"))
            q_meta = html.escape(q.get("meta", ""))
            meta_span = f'<small style="color:var(--fp-muted)">{q_meta}</small>' if q_meta else ""
            links.append(f'<a href="{q_href}" class="fp-jump-link"><span>{q_label}</span>{meta_span}</a>')
        jumps_html = (
            '<div class="fp-dock-section">'
            '<h4>Quick Jump Navigation</h4>'
            f'<div class="fp-jump-list">{"".join(links)}</div>'
            '</div>'
        )

    return f"""
<style>{DASHBOARD_CSS}</style>
<div class="fp-topbar" role="navigation" aria-label="Pipeline Floating Dashboard">
  <div class="fp-brand">
    <span class="fp-pipeline-tag">{html.escape(pipeline_name)}</span>
    <span>{html.escape(asset_title)}</span>
  </div>
  <div class="fp-stepper">
    {"".join(step_items)}
  </div>
  <div class="fp-actions">
    {extra_controls_html}
    <button type="button" class="fp-btn" id="fp-dock-toggle">Inspector Dock</button>
  </div>
</div>
<aside class="fp-dock" id="fp-floating-dock">
  <div class="fp-dock-section">
    <h4>Current Stage Status</h4>
    <div style="font-size:13px;font-weight:700;color:var(--fp-accent);">
      Active: {html.escape(str(current_stage))}
    </div>
    <div style="font-size:11px;color:var(--fp-muted);margin-top:4px;">
      Click any image in the workspace to inspect at full resolution (ESC to close).
    </div>
  </div>
  <div class="fp-dock-section">
    <h4>Live Viewport Evaluation</h4>
    <div class="fp-viewport-callout">
      <strong>Blender / Unreal Viewport Hand-off</strong>
      {html.escape(viewport_notice)}
    </div>
  </div>
  {jumps_html}
</aside>
<div class="fp-lightbox" id="fp-lightbox">
  <img id="fp-lightbox-img" src="" alt="Full-screen preview"/>
  <div class="fp-lightbox-cap" id="fp-lightbox-cap"></div>
</div>
<script>{DASHBOARD_JS}</script>
"""
