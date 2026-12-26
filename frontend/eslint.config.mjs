import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const config = [
  ...nextVitals,
  ...nextTs,
  {
    ignores: ["node_modules/**", ".next/**", "coverage/**", "next-env.d.ts"],
  },
  {
    rules: {
      // Keep dependency warnings visible. The existing external-store/data-fetch
      // effects are reviewed separately in the UX phase; this rule is too broad
      // for their current promise/localStorage synchronization pattern.
      "react-hooks/exhaustive-deps": "warn",
      "react-hooks/set-state-in-effect": "off",
    },
  },
];

export default config;
