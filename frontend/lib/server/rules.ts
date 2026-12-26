export const defaults: Record<string, number> = {
  delay_warning_min: 30,
  delay_critical_min: 60,
  delay_resolve_min: 12,
  delay_spike_min: 45,
  teleport_min_km: 5,
  teleport_factor: 1.6,
  deviation_km: 3,
  ghost_stall_ticks: 60,
  dwell_max_ticks: 300,
  data_gap_seconds: 120,
  provider_mismatch_km: 5,
  provider_delay_mismatch_min: 15,
};

const limits: Record<string, [number, number]> = {
  delay_warning_min: [1, 600], delay_critical_min: [2, 1440], delay_resolve_min: [0, 600],
  delay_spike_min: [1, 600], teleport_min_km: [0.1, 1000], teleport_factor: [1, 10],
  deviation_km: [0.1, 500], ghost_stall_ticks: [1, 100000], dwell_max_ticks: [1, 100000],
  data_gap_seconds: [5, 86400], provider_mismatch_km: [0.1, 1000],
  provider_delay_mismatch_min: [0, 600],
};

const globalRules = globalThis as typeof globalThis & { __br3dRules?: Record<string, number> };
if (!globalRules.__br3dRules) globalRules.__br3dRules = { ...defaults };

function normalized(rules: Record<string, number>): Record<string, number> {
  const result = { ...defaults, ...rules };
  if (result.delay_critical_min <= result.delay_warning_min) {
    result.delay_critical_min = Math.min(1440, result.delay_warning_min + 1);
  }
  if (result.delay_resolve_min >= result.delay_warning_min) {
    result.delay_resolve_min = Math.max(0, result.delay_warning_min / 2);
  }
  return result;
}

export function getRules(): Record<string, number> {
  globalRules.__br3dRules = normalized(globalRules.__br3dRules ?? { ...defaults });
  return { ...globalRules.__br3dRules };
}

export function updateRule(key: string, value: number): Record<string, number> | null {
  const limit = limits[key];
  if (!limit || !Number.isFinite(value) || value < limit[0] || value > limit[1]) return null;
  globalRules.__br3dRules = { ...getRules(), [key]: value };
  return getRules();
}

export { limits };
