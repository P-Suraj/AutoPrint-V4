// Colours, type, spacing and motion for the whole app: the one place they are written down.
// The identity is the website's (apps/web/src/styles.css): one flat accent, calm space, system font.
import { createContext, createElement, useContext, type ReactNode } from "react";
import { Platform, useColorScheme, type TextStyle } from "react-native";

export type Scheme = "light" | "dark";

// Inspired by the calm of a good payments app: a deep navy band at the top of a screen, white cards that float
// over its edge, one vivid blue, and a lot of air. Money and codes are large and set in even-width figures.
const light = {
  bg: "#f3f5fa",          // behind everything
  card: "#ffffff",        // surfaces
  ink: "#0b1533",         // main text
  muted: "#5b6785",       // secondary text
  line: "#e5e9f2",        // hairlines and borders
  sunken: "#eef1f7",      // the trough of a Segmented, a Skeleton
  raised: "#ffffff",      // the thumb of a Segmented
  brand: "#2b6bff",       // the one accent, as a fill (white goes on it)
  brandInk: "#1f5bf0",    // the accent as text or an icon on bg/card
  brandSoft: "#eaf1ff",
  onBrand: "#ffffff",
  ok: "#12b76a",          // filled marks (white goes on it)
  okInk: "#067647",       // the same green, dark enough for text
  okSoft: "#e8f8f0",
  warn: "#b54708",
  warnSoft: "#fff6e5",
  err: "#d92d20",
  errSoft: "#fef0ef",
  placeholder: "#98a2b8",
  hero: "#0a1f4e",        // the navy band at the top of a screen
  heroEdge: "#173a8f",    // where its gradient ends
  shadow: "#0b1533",
};

export type Colors = typeof light;

const dark: Colors = {
  bg: "#070d1c",
  card: "#0f1830",
  ink: "#e9eef8",
  muted: "#98a3bd",
  line: "#1e2a47",
  sunken: "#16213c",
  raised: "#26355a",
  brand: "#3b78ff",
  brandInk: "#8eb2ff",
  brandSoft: "#14224a",
  onBrand: "#ffffff",
  ok: "#17b26a",
  okInk: "#47cd89",
  okSoft: "#0b2a1d",
  warn: "#f7b955",
  warnSoft: "#2a1f0c",
  err: "#f97066",
  errSoft: "#2d1412",
  placeholder: "#5b6b84",
  hero: "#0b1a3f",
  heroEdge: "#132d6b",
  shadow: "#000000",
};

/** The colours of anything drawn on the navy band: the same names, so every building block works there unchanged. */
const onHero = (base: Colors): Colors => ({
  ...base,
  bg: base.hero,
  card: "rgba(255,255,255,0.08)",
  ink: "#ffffff",
  muted: "rgba(255,255,255,0.70)",
  line: "rgba(255,255,255,0.16)",
  sunken: "rgba(255,255,255,0.10)",
  brandInk: "#a9c4ff",
  brandSoft: "rgba(255,255,255,0.12)",
  okInk: "#6ce9a6",
  okSoft: "rgba(18,183,106,0.22)",
  warn: "#fec84b",
  warnSoft: "rgba(254,200,75,0.16)",
  err: "#fda29b",
  errSoft: "rgba(253,162,155,0.16)",
});

export const palettes: Record<Scheme, Colors> = { light, dark };

/** Spacing steps in dp. Use these, not loose numbers. `screen` is the side padding of every screen. */
export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32, screen: 16 } as const;

/** Corner radii. `card` is the website's 16; controls use 12. */
export const radius = { card: 20, control: 14, small: 8, hero: 28, pill: 999 } as const;

/** Smallest height and width of anything that can be pressed. */
export const TOUCH = 48;

/** One easing (the website's cubic-bezier) and three lengths. Only transform and opacity ever move. */
export const motion = { fast: 140, base: 280, slow: 500, easing: [0.22, 0.61, 0.36, 1] as const } as const;

const mono = Platform.select({ ios: "Menlo", android: "monospace", default: "ui-monospace, 'Cascadia Mono', Consolas, monospace" });

/** Text styles. No fixed heights anywhere, so the largest system text size still fits. */
export const type = {
  display: { fontSize: 40, lineHeight: 46, fontWeight: "800", letterSpacing: -1, fontVariant: ["tabular-nums"] },
  title: { fontSize: 28, lineHeight: 34, fontWeight: "800", letterSpacing: -0.6 },
  heading: { fontSize: 18, lineHeight: 24, fontWeight: "700" },
  body: { fontSize: 16, lineHeight: 24, fontWeight: "400" },
  meta: { fontSize: 14, lineHeight: 20, fontWeight: "400" },
  eyebrow: { fontSize: 12, lineHeight: 16, fontWeight: "600", letterSpacing: 1, textTransform: "uppercase" },
  code: { fontSize: 30, lineHeight: 38, fontWeight: "700", letterSpacing: 5, fontFamily: mono },
} satisfies Record<string, TextStyle>;

export type TextVariant = keyof typeof type;
export const monoFont = mono;

export type Theme = { scheme: Scheme; colors: Colors; onHero?: boolean };

const ThemeContext = createContext<Theme | null>(null);

/**
 * Follows the phone's light or dark setting. Pass `scheme` to force one (the gallery does, to show both).
 * Wrap the app once in app/_layout.tsx; nothing else needs it.
 */
export function ThemeProvider({ scheme, children }: { scheme?: Scheme; children: ReactNode }) {
  const system = useColorScheme();
  const chosen: Scheme = scheme ?? (system === "dark" ? "dark" : "light");
  return createElement(ThemeContext.Provider, { value: { scheme: chosen, colors: palettes[chosen] } }, children);
}

/** Everything inside is drawn for the navy band (white text, translucent surfaces). Used by `Hero`. */
export function OnHero({ children }: { children: ReactNode }) {
  const t = useTheme();
  return createElement(ThemeContext.Provider, { value: { scheme: t.scheme, colors: onHero(palettes[t.scheme]), onHero: true } }, children);
}

/** A soft lift for a card on the page. Light only: in the dark a hairline does the work. */
export function lift(t: Theme, level: 1 | 2 = 1) {
  if (t.scheme === "dark" || t.onHero) return null;
  return level === 1
    ? { shadowColor: t.colors.shadow, shadowOpacity: 0.06, shadowRadius: 14, shadowOffset: { width: 0, height: 6 }, elevation: 2 }
    : { shadowColor: t.colors.shadow, shadowOpacity: 0.12, shadowRadius: 24, shadowOffset: { width: 0, height: 12 }, elevation: 6 };
}

/** The colours for the current scheme. Works without a provider (light), so a component can be tested alone. */
export function useTheme(): Theme {
  return useContext(ThemeContext) ?? { scheme: "light", colors: light };
}
