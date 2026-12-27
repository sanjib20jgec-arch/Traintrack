"use client";

import { useEffect, useRef } from "react";

interface Options {
  onSearch: () => void;
  onCloseDetail: () => void;
  detailOpen: boolean;
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || Boolean(target.closest('[contenteditable="true"]')) ||
    ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

/** Dashboard-level shortcuts which do not steal keys from forms or dialogs. */
export function useKeyboardShortcuts({ onSearch, onCloseDetail, detailOpen }: Options) {
  const current = useRef({ onSearch, onCloseDetail, detailOpen });
  useEffect(() => { current.current = { onSearch, onCloseDetail, detailOpen }; }, [onSearch, onCloseDetail, detailOpen]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      const modalOpen = Boolean(document.querySelector('[role="dialog"]'));
      if (event.key === "/" && !isEditableTarget(event.target) && !modalOpen) {
        event.preventDefault();
        current.current.onSearch();
        return;
      }
      if (event.key === "Escape" && current.current.detailOpen && !modalOpen) {
        event.preventDefault();
        current.current.onCloseDetail();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, []);
}
