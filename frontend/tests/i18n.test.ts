import { describe, expect, it } from "vitest";
import { localizeSeverity, localizeToken, translate, translations } from "../lib/translations";
import type { Language } from "../lib/i18nTypes";

const languages: Language[] = ["en", "hi", "bn"];
const placeholders = (value: string) => Array.from(value.matchAll(/\{([A-Za-z0-9_]+)\}/g), (match) => match[1]).sort();

describe("localized UI catalog", () => {
  it("has identical keys and interpolation fields in every language", () => {
    const englishKeys = Object.keys(translations.en).sort();
    for (const language of languages.slice(1)) {
      expect(Object.keys(translations[language]).sort()).toEqual(englishKeys);
    }
    for (const key of englishKeys) {
      const expected = placeholders(translations.en[key]);
      for (const language of languages) {
        expect(translations[language][key].trim(), `${language}:${key}`).not.toBe("");
        expect(placeholders(translations[language][key]), `${language}:${key}`).toEqual(expected);
      }
    }
  });

  it("interpolates values without losing unknown fields", () => {
    expect(translate("en", "pageStatus", { page: 2, pages: 8 })).toBe("Page 2 of 8");
    expect(translate("en", "pageStatus", { page: 2 })).toBe("Page 2 of {pages}");
    expect(translate("hi", "missingKey")).toBe("missingKey");
  });

  it("localizes known API tokens but preserves source data values", () => {
    expect(localizeToken("hi", "stale")).toBe(translations.hi.stale);
    expect(localizeToken("bn", "osm")).toBe(translations.bn.routeSourceOsm);
    expect(localizeToken("hi", "anomaly:ghost")).toBe(translations.hi.anomalyGhost);
    expect(localizeSeverity("bn", "critical")).toBe(translations.bn.severityCritical);
    expect(localizeToken("en", "high")).toBe(translations.en.confidenceHigh);
    expect(localizeToken("en", "a-provider-specific-value")).toBe("a-provider-specific-value");
  });
});
