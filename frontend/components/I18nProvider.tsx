"use client";

import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Language = "en" | "hi" | "bn";
export type Theme = "dark" | "light" | "high-contrast";

const dictionaries: Record<Language, Record<string, string>> = {
  en: {
    appTitle: "Bharat Rail 3D", demoBadge: "DEMO · SIMULATED TELEMETRY",
    subtitle: "National railway monitoring digital twin — not a live NTES feed",
    shareView: "Share view", alertRules: "Alert rules", exportCsv: "Export CSV", exportJson: "Export JSON",
    trains: "Trains", stations: "Stations", alerts: "Alerts", analytics: "Stats",
    searchPlaceholder: "Search train no/name or station…", allStatuses: "All statuses",
    running: "Running", delayed: "Delayed (30m+)", allZones: "All zones", allDivisions: "All divisions",
    mapSettings: "Map settings", mapLayers: "Map layers", routes: "Routes", stationLayer: "Stations",
    labels: "Train labels", boundary: "India boundary", zoneExtents: "Zone extents",
    heatmaps: "Delay heatmap", cameraFollow: "Camera follow", settingsSaved: "Settings saved in this browser.",
    shareLinkCopied: "Share link copied.", copyLink: "Copy the URL from your browser to share this view.",
    telemetryUnavailable: "Telemetry unavailable — the simulator is not broadcasting. Check the backend and retry.",
    retry: "Retry", retryAll: "Retry all", staleStream: "LIVE STREAM STALE — positions may be frozen. REST data is still shown with its freshness badges.",
    someSourcesFailed: "Some data sources failed; showing the last successful values.", dismiss: "Dismiss",
    nationalOverview: "National overview", selectPrompt: "Select a train or station to inspect it. Orange markers are DEMO-simulated positions.",
    waitingBackend: "Waiting for backend…", weather: "Weather", loadingWeather: "Loading weather…",
    weatherUnconfigured: "Weather layer not configured. No data shown rather than fabricated data.",
    provider: "Provider", arrivals: "Arrivals", departures: "Departures", close: "Close", directLink: "Direct link",
    replay: "replay", historicalReplay: "Historical replay", loadingReplay: "Loading replay points…",
    journeyStops: "Journey stops", raiseAlert: "Raise delay alert", predicted: "predicted",
    onTime: "On time", freshness: "Freshness", noAlerts: "No alerts.", noTrains: "No trains match.",
    noStations: "No stations match.", accessibleList: "Accessible train & station list",
    accessibleHint: "Keyboard and screen-reader alternative to the canvas map.", language: "Language", theme: "Theme",
    dark: "Dark", light: "Light", highContrast: "High contrast", savedSearches: "Saved searches",
    saveSearch: "Save search", clearFilters: "Clear filters", measure: "Measure distance", minimap: "Minimap",
    route: "Route", zone: "Zone", division: "Division", resolve: "Resolve", pause: "Pause", play: "Play",
    rulesSaved: "Alert rules saved.", rulesLoadError: "Could not load alert rules.", rulesSaveError: "Could not save rules — check values and permissions.",
    temperature: "Temperature", wind: "Wind", weatherCode: "Weather code", observed: "Observed",
    delay: "Delay", heading: "Heading", progress: "Progress",
    loading: "Loading…", error: "Something went wrong. Please retry.", noData: "No data yet.",
  },
  hi: {
    appTitle: "भारत रेल 3D", demoBadge: "डेमो · सिमुलेटेड टेलीमेट्री",
    subtitle: "राष्ट्रीय रेलवे मॉनिटरिंग डिजिटल ट्विन — लाइव NTES फीड नहीं",
    shareView: "व्यू शेयर करें", alertRules: "अलर्ट नियम", exportCsv: "CSV निर्यात", exportJson: "JSON निर्यात",
    trains: "ट्रेन", stations: "स्टेशन", alerts: "अलर्ट", analytics: "आंकड़े",
    searchPlaceholder: "ट्रेन संख्या/नाम या स्टेशन खोजें…", allStatuses: "सभी स्थितियां",
    running: "चल रही", delayed: "विलंबित (30m+)", allZones: "सभी ज़ोन", allDivisions: "सभी डिवीजन",
    mapSettings: "मानचित्र सेटिंग", mapLayers: "मानचित्र लेयर", routes: "रूट", stationLayer: "स्टेशन",
    labels: "ट्रेन लेबल", boundary: "भारत सीमा", zoneExtents: "ज़ोन सीमा (संकेतिक)",
    heatmaps: "विलंब हीटमैप", cameraFollow: "कैमरा फॉलो", settingsSaved: "सेटिंग इस ब्राउज़र में सहेजी गई।",
    shareLinkCopied: "शेयर लिंक कॉपी हुआ।", copyLink: "इसे शेयर करने के लिए ब्राउज़र का URL कॉपी करें।",
    telemetryUnavailable: "टेलीमेट्री उपलब्ध नहीं — सिम्युलेटर ब्रॉडकास्ट नहीं कर रहा। बैकएंड जांचें और पुनः प्रयास करें।",
    retry: "पुनः प्रयास", retryAll: "सभी पुनः प्रयास", staleStream: "लाइव स्ट्रीम पुरानी — स्थान स्थिर हो सकता है। REST डेटा freshness बैज के साथ दिख रहा है।",
    someSourcesFailed: "कुछ डेटा स्रोत विफल; पिछले सफल मान दिख रहे हैं।", dismiss: "बंद करें",
    nationalOverview: "राष्ट्रीय अवलोकन", selectPrompt: "विवरण देखने के लिए ट्रेन या स्टेशन चुनें। नारंगी मार्कर डेमो सिम्युलेशन हैं।",
    waitingBackend: "बैकएंड की प्रतीक्षा…", weather: "मौसम", loadingWeather: "मौसम लोड हो रहा…",
    weatherUnconfigured: "मौसम लेयर कॉन्फ़िगर नहीं है। नकली डेटा नहीं दिखाया गया।",
    provider: "प्रदाता", arrivals: "आगमन", departures: "प्रस्थान", close: "बंद", directLink: "सीधा लिंक",
    replay: "रीप्ले", historicalReplay: "ऐतिहासिक रीप्ले", loadingReplay: "रीप्ले बिंदु लोड हो रहे…",
    journeyStops: "यात्रा स्टॉप", raiseAlert: "विलंब अलर्ट बनाएं", predicted: "अनुमानित",
    onTime: "समय पर", freshness: "ताजी स्थिति", noAlerts: "कोई अलर्ट नहीं।", noTrains: "कोई ट्रेन नहीं मिली।",
    noStations: "कोई स्टेशन नहीं मिला।", accessibleList: "एक्सेसिबल ट्रेन और स्टेशन सूची",
    accessibleHint: "कैनवास मानचित्र का कीबोर्ड और स्क्रीन-रीडर विकल्प।", language: "भाषा", theme: "थीम",
    dark: "गहरा", light: "हलका", highContrast: "उच्च कॉन्ट्रास्ट", savedSearches: "सहेजी खोजें",
    saveSearch: "खोज सहेजें", clearFilters: "फ़िल्टर हटाएं", measure: "दूरी मापें", minimap: "मिनीमैप",
    route: "रूट", zone: "ज़ोन", division: "डिवीजन", resolve: "हल करें", pause: "रोकें", play: "चलाएं",
    rulesSaved: "अलर्ट नियम सहेजे गए।", rulesLoadError: "अलर्ट नियम लोड नहीं हो सके।", rulesSaveError: "नियम सहेजे नहीं जा सके — मान और अनुमति जांचें।",
    temperature: "तापमान", wind: "हवा", weatherCode: "मौसम कोड", observed: "अवलोकन",
    delay: "विलंब", heading: "दिशा", progress: "प्रगति",
    loading: "लोड हो रहा…", error: "कुछ गलत हुआ। पुनः प्रयास करें।", noData: "अभी कोई डेटा नहीं।",
  },
  bn: {
    appTitle: "ভারত রেল 3D", demoBadge: "ডেমো · সিমুলেটেড টেলিমেট্রি",
    subtitle: "জাতীয় রেল মনিটরিং ডিজিটাল টুইন — লাইভ NTES ফিড নয়",
    shareView: "ভিউ শেয়ার করুন", alertRules: "অ্যালার্ট নিয়ম", exportCsv: "CSV রপ্তানি", exportJson: "JSON রপ্তানি",
    trains: "ট্রেন", stations: "স্টেশন", alerts: "অ্যালার্ট", analytics: "পরিসংখ্যান",
    searchPlaceholder: "ট্রেন নম্বর/নাম বা স্টেশন খুঁজুন…", allStatuses: "সব অবস্থা",
    running: "চলমান", delayed: "বিলম্বিত (৩০ম+)", allZones: "সব জোন", allDivisions: "সব বিভাগ",
    mapSettings: "ম্যাপ সেটিং", mapLayers: "ম্যাপ লেয়ার", routes: "রুট", stationLayer: "স্টেশন",
    labels: "ট্রেন লেবেল", boundary: "ভারত সীমান্ত", zoneExtents: "জোন সীমান্ত (ইঙ্গিতমূলক)",
    heatmaps: "বিলম্ব হিটম্যাপ", cameraFollow: "ক্যামেরা ফলো", settingsSaved: "সেটিং এই ব্রাউজারে সংরক্ষিত।",
    shareLinkCopied: "শেয়ার লিংক কপি হয়েছে।", copyLink: "এটি শেয়ার করতে ব্রাউজারের URL কপি করুন।",
    telemetryUnavailable: "টেলিমেট্রি unavailable — সিমুলেটর সম্প্রচার করছে না। ব্যাকএন্ড দেখুন ও আবার চেষ্টা করুন।",
    retry: "আবার চেষ্টা", retryAll: "সব আবার চেষ্টা", staleStream: "লাইভ स्ट्रीम পুরনো — অবস্থান স্থির থাকতে পারে। REST ডেটা freshness badge-সহ দেখানো হচ্ছে।",
    someSourcesFailed: "কিছু ডেটা সোর্স ব্যর্থ; আগের সফল মান দেখানো হচ্ছে।", dismiss: "বাতিল",
    nationalOverview: "জাতীয় সারসংক্ষেপ", selectPrompt: "বিবরণ দেখতে ট্রেন বা স্টেশন নির্বাচন করুন। কমলা মার্কার ডেমো সিমুলেশন।",
    waitingBackend: "ব্যাকএন্ডের অপেক্ষা…", weather: "আবহাওয়া", loadingWeather: "আবহাওয়া লোড হচ্ছে…",
    weatherUnconfigured: "আবহাওয়া লেয়ার কনফিগার নয়। ভুয়া ডেটা দেখানো হয়নি।",
    provider: "প্রদানকারী", arrivals: "আগমন", departures: "প্রস্থান", close: "বন্ধ", directLink: "সরাসরি লিংক",
    replay: "রিপ্লে", historicalReplay: "ঐতিহাসিক রিপ্লে", loadingReplay: "রিপ্লে পয়েন্ট লোড হচ্ছে…",
    journeyStops: "যাত্রার স্টপ", raiseAlert: "বিলম্ব অ্যালার্ট তৈরি করুন", predicted: "অনুমিত",
    onTime: "সময়মতো", freshness: "তাজা অবস্থা", noAlerts: "কোন অ্যালার্ট নেই।", noTrains: "কোন ট্রেন মেলেনি।",
    noStations: "কোন স্টেশন মেলেনি।", accessibleList: "অ্যাক্সেসিবল ট্রেন ও স্টেশন তালিকা",
    accessibleHint: "ক্যানভাস ম্যাপের কীবোর্ড ও স্ক্রিন-রিডার বিকল্প।", language: "ভাষা", theme: "থিম",
    dark: "গাঢ়", light: "হালকা", highContrast: "উচ্চ কনট্রাস্ট", savedSearches: "সংরক্ষিত অনুসন্ধান",
    saveSearch: "অনুসন্ধান সংরক্ষণ", clearFilters: "ফিল্টার মুছুন", measure: "দূরত্ব মাপুন", minimap: "মিনিম্যাপ",
    route: "রুট", zone: "জোন", division: "বিভাগ", resolve: "নিষ্পত্তি", pause: "থামুন", play: "চালান",
    rulesSaved: "অ্যালার্ট নিয়ম সংরক্ষিত হয়েছে।", rulesLoadError: "অ্যালার্ট নিয়ম লোড করা যায়নি।", rulesSaveError: "নियम সংরক্ষণ করা যায়নি — মান ও অনুমতি দেখুন।",
    temperature: "তাপমাত্রা", wind: "বাতাস", weatherCode: "আবহাওয়া কোড", observed: "পর্যবেক্ষণ",
    delay: "বিলম্ব", heading: "দিক", progress: "অগ্রগতি",
    loading: "লোড হচ্ছে…", error: "কিছু সমস্যা হয়েছে। আবার চেষ্টা করুন।", noData: "এখনও কোনো ডেটা নেই।",
  },
};

interface I18nValue {
  language: Language;
  theme: Theme;
  setLanguage: (language: Language) => void;
  setTheme: (theme: Theme) => void;
  t: (key: string) => string;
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
    t: (key: string) => dictionaries[language][key] ?? dictionaries.en[key] ?? key,
  }), [language, theme]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const value = useContext(I18nContext);
  if (!value) throw new Error("useI18n must be used inside I18nProvider");
  return value;
}
