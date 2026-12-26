"use client";

import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Language, Theme, TranslationValues } from "../lib/i18nTypes";
import { localizeSeverity, localizeToken, translate } from "../lib/translations";

export type { Language, Theme } from "../lib/i18nTypes";

interface I18nValue {
  language: Language;
  theme: Theme;
  setLanguage: (language: Language) => void;
  setTheme: (theme: Theme) => void;
  t: (key: string, values?: TranslationValues) => string;
  localize: (value: string) => string;
  localizeSeverity: (value: string) => string;
}

const I18nContext = createContext<I18nValue | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [language, setLanguage] = useState<Language>("en");
  const [theme, setTheme] = useState<Theme>("dark");

  useEffect(() => {
    try {
      const savedLanguage = localStorage.getItem("br3d-language") as Language | null;
      const savedTheme = localStorage.getItem("br3d-theme") as Theme | null;
      if (savedLanguage && ["en", "hi", "bn"].includes(savedLanguage)) setLanguage(savedLanguage);
      if (savedTheme && ["dark", "light", "high-contrast"].includes(savedTheme)) setTheme(savedTheme);
    } catch { /* storage can be disabled */ }
  }, []);

  useEffect(() => {
    document.documentElement.lang = language;
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("br3d-language", language);
      localStorage.setItem("br3d-theme", theme);
    } catch { /* storage can be disabled */ }
  }, [language, theme]);

  const value = useMemo<I18nValue>(() => ({
    language, theme, setLanguage, setTheme,
    t: (key: string, values?: TranslationValues) => translate(language, key, values),
    localize: (value: string) => localizeToken(language, value),
    localizeSeverity: (value: string) => localizeSeverity(language, value),
  }), [language, theme]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const value = useContext(I18nContext);
  if (!value) throw new Error("useI18n must be used inside I18nProvider");
  return value;
}
