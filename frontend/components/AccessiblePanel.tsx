"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { focusableElements, trapPanelTab } from "../lib/a11y";
import { useI18n } from "./I18nProvider";

interface Props {
  id: string;
  label: string;
  className?: string;
  onClose: () => void;
  children: ReactNode;
}

/** A modal control panel with predictable keyboard focus and inert background. */
export default function AccessiblePanel({ id, label, className = "", onClose, children }: Props) {
  const { t } = useI18n();
  const panelRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  useEffect(() => { closeRef.current = onClose; }, [onClose]);

  useEffect(() => {
    const panel = panelRef.current;
    if (!panel) return;
    const returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const shell = document.querySelector<HTMLElement>(".app-shell");
    const shellWasInert = shell?.hasAttribute("inert") ?? false;
    shell?.setAttribute("inert", "");
    const preferred = panel.querySelector<HTMLElement>("[data-autofocus]") ?? focusableElements(panel)[0];
    preferred?.focus();
    return () => {
      if (shell && !shellWasInert) shell.removeAttribute("inert");
      if (returnFocus?.isConnected) returnFocus.focus();
    };
  }, []);

  const content = (
    <>
      <div className="panel-backdrop" aria-hidden="true" onClick={onClose} />
      <div
        ref={panelRef}
        id={id}
        className={`map-settings-panel ${className}`.trim()}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            closeRef.current();
            return;
          }
          if (panelRef.current) trapPanelTab(event.nativeEvent, panelRef.current);
        }}
      >
        <div className="panel-heading-row">
          <span className="sr-only">{label}</span>
          <button type="button" className="small-btn panel-close" onClick={onClose} aria-label={t("close")}>
            ×
          </button>
        </div>
        {children}
      </div>
    </>
  );
  if (typeof document === "undefined") return null;
  return createPortal(content, document.body);
}
