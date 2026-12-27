/** @vitest-environment jsdom */
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useKeyboardShortcuts } from "../hooks/useKeyboardShortcuts";

function Harness({ detailOpen = true, onSearch, onCloseDetail }: {
  detailOpen?: boolean;
  onSearch: () => void;
  onCloseDetail: () => void;
}) {
  useKeyboardShortcuts({ onSearch, onCloseDetail, detailOpen });
  return <><input aria-label="Search" /><button type="button">Outside</button></>;
}

afterEach(cleanup);

describe("dashboard keyboard shortcuts", () => {
  it("uses / for search without stealing it from form fields", () => {
    const onSearch = vi.fn();
    render(<Harness onSearch={onSearch} onCloseDetail={vi.fn()} />);
    fireEvent.keyDown(document.body, { key: "/" });
    expect(onSearch).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "/" });
    expect(onSearch).toHaveBeenCalledTimes(1);
  });

  it("closes an open detail on Escape but not while a dialog is open", () => {
    const onCloseDetail = vi.fn();
    const { rerender } = render(<Harness onSearch={vi.fn()} onCloseDetail={onCloseDetail} />);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onCloseDetail).toHaveBeenCalledTimes(1);
    rerender(<><div role="dialog">Modal</div><Harness onSearch={vi.fn()} onCloseDetail={onCloseDetail} /></>);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onCloseDetail).toHaveBeenCalledTimes(1);
  });

  it("does not close when no detail is open", () => {
    const onCloseDetail = vi.fn();
    render(<Harness detailOpen={false} onSearch={vi.fn()} onCloseDetail={onCloseDetail} />);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onCloseDetail).not.toHaveBeenCalled();
  });
});
