// One icon family for the whole app: Feather (thin strokes, the same drawings as the website's icons).
import Feather from "@expo/vector-icons/Feather";
import { useTheme } from "../theme";
import type { Tone } from "./Text";

export type IconName = keyof typeof Feather.glyphMap;

/** Decorative by default (hidden from the screen reader): the words next to it carry the meaning. */
export function Icon({ name, size = 20, tone = "ink", color }: { name: IconName; size?: number; tone?: Tone; color?: string }) {
  const { colors: c } = useTheme();
  const byTone = { ink: c.ink, muted: c.muted, brand: c.brandInk, ok: c.okInk, warn: c.warn, err: c.err, onBrand: c.onBrand }[tone];
  return <Feather name={name} size={size} color={color ?? byTone} accessibilityElementsHidden importantForAccessibility="no" />;
}
