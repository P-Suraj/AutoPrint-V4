import { Text as RNText, type TextProps as RNTextProps } from "react-native";
import { type, useTheme, type Colors, type TextVariant } from "../theme";

export type Tone = "ink" | "muted" | "brand" | "ok" | "warn" | "err" | "onBrand";

const toneColor = (c: Colors, tone: Tone): string =>
  ({ ink: c.ink, muted: c.muted, brand: c.brandInk, ok: c.okInk, warn: c.warn, err: c.err, onBrand: c.onBrand })[tone];

export type TextProps = RNTextProps & {
  /** title: one per screen. heading: a card or section. body: sentences. meta: secondary. eyebrow: a small label above. code: order and shop codes. */
  variant?: TextVariant;
  /** Colour by meaning. Default: ink, except meta and eyebrow which are muted. */
  tone?: Tone;
  align?: "left" | "center" | "right";
  /** Makes body or meta text semibold. */
  strong?: boolean;
};

/** All text in the app goes through this, so sizes and colours stay in theme.ts. */
export function Text({ variant = "body", tone, align, strong, style, ...rest }: TextProps) {
  const { colors } = useTheme();
  const color = toneColor(colors, tone ?? (variant === "meta" || variant === "eyebrow" ? "muted" : "ink"));
  return (
    <RNText
      accessibilityRole={variant === "title" || variant === "heading" ? "header" : undefined}
      {...rest}
      style={[type[variant], { color }, align && { textAlign: align }, strong && { fontWeight: "600" }, style]}
    />
  );
}
