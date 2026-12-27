export interface ViewState {
  train: string | null;
  station: string | null;
  tab: string | null;
  search: string;
  status: string;
  zone: string;
  division: string;
}

export type ViewStateInput = Partial<Record<keyof ViewState, string | null>>;

/** Read the shareable dashboard state without changing unrelated URL params. */
export function readViewState(input: string | URLSearchParams): ViewState {
  const params = typeof input === "string" ? new URLSearchParams(input) : input;
  return {
    train: params.get("train"),
    station: params.get("station"),
    tab: params.get("tab"),
    search: params.get("q") ?? params.get("search") ?? "",
    status: params.get("status") ?? "",
    zone: params.get("zone") ?? "",
    division: params.get("division") ?? "",
  };
}

function setOrDelete(params: URLSearchParams, key: string, value: string | null | undefined) {
  if (value) params.set(key, value);
  else params.delete(key);
}

/** Apply dashboard state to a URL in place, preserving unrelated parameters. */
export function applyViewState(url: URL, state: ViewStateInput): void {
  const params = url.searchParams;
  if ("train" in state) setOrDelete(params, "train", state.train);
  if ("station" in state) setOrDelete(params, "station", state.station);
  if ("tab" in state) {
    // The trains tab is the default and does not need a URL parameter.
    setOrDelete(params, "tab", state.tab && state.tab !== "trains" ? state.tab : null);
  }
  if ("search" in state) {
    params.delete("search"); // Remove the legacy spelling when normalising.
    setOrDelete(params, "q", state.search);
  }
  if ("status" in state) setOrDelete(params, "status", state.status);
  if ("zone" in state) setOrDelete(params, "zone", state.zone);
  if ("division" in state) setOrDelete(params, "division", state.division);
}

/** Keep direct train/station routes consistent with the current selection.
 * Otherwise closing a detail leaves a route that reopens the old selection on
 * reload, and switching selection types can make a shared URL ambiguous.
 */
export function normalizeDashboardPath(
  url: URL,
  state: Pick<ViewStateInput, "train" | "station">,
): void {
  const directRoute = url.pathname.startsWith("/train/") || url.pathname.startsWith("/station/");
  if (!directRoute) return;
  const train = typeof state.train === "string" && state.train ? state.train : null;
  const station = typeof state.station === "string" && state.station ? state.station : null;
  if (train) url.pathname = `/train/${encodeURIComponent(train)}`;
  else if (station) url.pathname = `/station/${encodeURIComponent(station)}`;
  else url.pathname = "/";
}
