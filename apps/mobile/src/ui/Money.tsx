import { rupees } from "../shared/estimate";
import { Text, type TextProps } from "./Text";

/**
 * Paise to words for the eye: 600 -> "₹6", 1250 -> "₹12.50", 30000000 -> "₹3,00,000".
 * Money is whole paise everywhere; nothing is ever divided into a fraction. Anything that is not a whole
 * number of paise shows as a dash rather than a wrong amount.
 */
export function formatMoney(paise: number): string {
  if (!Number.isSafeInteger(paise)) return "–";
  return paise < 0 ? `-${rupees(-paise)}` : rupees(paise);
}

/** An amount as text. Takes every `Text` prop (variant, tone, strong). Read aloud as "6 rupees". */
export function Money({ paise, ...text }: { paise: number } & Omit<TextProps, "children">) {
  const shown = formatMoney(paise);
  return <Text accessibilityLabel={shown.replace("₹", "") + " rupees"} {...text}>{shown}</Text>;
}
