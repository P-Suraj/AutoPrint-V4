// Colours, type, spacing and motion for the whole app: the one place they are written down.
// The identity is the website's (apps/web/src/styles.css): one flat accent, calm space, system font.
import { createContext, createElement, useContext, type ReactNode } from "react";
import { Platform, useColorScheme, type TextStyle } from "react-native";

export type Scheme = "light" | "dark";

const light = {
  bg: "#f4f6fb",          // behind everything
  card: "#ffffff",        // surfaces
  ink: "#0f172a",         // main text
  muted: "#566378",       // secondary text
  line: "#e2e8f0",        // hairlines and borders
  sunken: "#eef1f6",      // the trough of a Segmented, a Skeleton
  raised: "#ffffff",      // the thumb of a Segmented
  brand: "#1d4ed8",       // the one accent, as a fill (white goes on it)
  brandInk: "#1d4ed8",    // the accent as text or an icon on bg/card
  brandSoft: "#eef2ff",
  onBrand: "#ffffff",
  ok: "#059669",          // filled marks (white goes on it)
  okInk: "#047857",       // the same green, dark enough for text
  okSoft: "#ecfdf5",
  warn: "#b45309",
  warnSoft: "#fffbeb",
  err: "#b91c1c",
  errSoft: "#fef2f2",
  placeholder: "#94a3b8",
};

export type Colors = typeof light;

const dark: Colors = {
  bg: "#0b1120",
  card: "#131c2e",
  ink: "#e8edf5",
  muted: "#9aa7ba",
  line: "#25324a",
  sunken: "#1a2438",
  raised: "#2f3d5a",
  brand: "#2f5fe0",
  brandInk: "#9db8ff",
  brandSoft: "#18233f",
  onBrand: "#ffffff",
  ok: "#059669",
  okInk: "#34d399",
  okSoft: "#0c2a22",
  warn: "#fbbf24",
  warnSoft: "#2b2110",
  err: "#f87171",
  errSoft: "#2e1516",
  placeholder: "#5b6b84",
};

export const palettes: Record<Scheme, Colors> = { light, dark };

/** Spacing steps in dp. Use these, not loose numbers. `screen` is the side padding of every screen. */
export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32, screen: 16 } as const;

/** Corner radii. `card` is the website's 16; controls use 12. */
export const radius = { card: 16, control: 12, small: 8, pill: 999 } as const;

/** Smallest height and width of anything that can be pressed. */
export const TOUCH = 48;

/** One easing (the website's cubic-bezier) and three lengths. Only transform and opacity ever move. */
export const motion = { fast: 140, base: 280, slow: 500, easing: [0.22, 0.61, 0.36, 1] as const } as const;

const mono = Platform.select({ ios: "Menlo", android: "monospace", default: "ui-monospace, 'Cascadia Mono', Consolas, monospace" });

/** Text styles. No fixed heights anywhere, so the largest system text size still fits. */
export const type = {
  title: { fontSize: 28, lineHeight: 34, fontWeight: "700", letterSpacing: -0.5 },
  heading: { fontSize: 18, lineHeight: 24, fontWeight: "700" },
  body: { fontSize: 16, lineHeight: 24, fontWeight: "400" },
  meta: { fontSize: 14, lineHeight: 20, fontWeight: "400" },
  eyebrow: { fontSize: 12, lineHeight: 16, fontWeight: "600", letterSpacing: 1, textTransform: "uppercase" },
  code: { fontSize: 28, lineHeight: 36, fontWeight: "700", letterSpacing: 4, fontFamily: mono },
} satisfies Record<string, TextStyle>;

export type TextVariant = keyof typeof type;
export const monoFont = mono;

export type Theme = { scheme: Scheme; colors: Colors };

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

/** The colours for the current scheme. Works without a provider (light), so a component can be tested alone. */
export function useTheme(): Theme {
  return useContext(ThemeContext) ?? { scheme: "light", colors: light };
}
