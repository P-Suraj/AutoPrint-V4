// The bar pinned to the bottom: the price so far and the one main button. The amount stays in the same place
// when the exact price replaces the estimate; only the small words beside it change.
import { StyleSheet, View } from "react-native";
import type { Schemas } from "../api";
import { rupees } from "../shared/estimate";
import { space } from "../theme";
import { Button, Money, Note, Text, formatMoney } from "../ui";
import { filesText, sidesText, type Check, type Stage, type Totals } from "./logic";

export type PriceFooterProps = {
  stage: Stage;
  checks: Check[];
  totals: Totals;
  /** The server's price, only while it still matches the settings on screen. */
  quote: Schemas["QuoteResponse"] | null;
  /** False when the shop's price list could not be read: there is no estimate, the exact price still works. */
  hasRates: boolean;
  /** "Pay at the counter" or "Pay online after sending". */
  pay: string;
  working: "price" | "send" | null;
  error: string | null;
  onPrice: () => void;
  onSend: () => void;
};

function words({ stage, checks, totals, quote, hasRates, pay }: PriceFooterProps): { caption: string; detail: string | null; paise: number | null; alarm: boolean } {
  if (stage.kind === "blocked") return { caption: stage.message, detail: null, paise: null, alarm: stage.why !== "uploading" };
  if (stage.kind === "exact" && quote) {
    const one = quote.items.length === 1 ? quote.items[0] : null;
    const what = one ? `${sidesText(one.printed_sides)} × ${rupees(one.paise_per_side)}` : filesText(quote.items.length);
    return { caption: "Exact price", detail: `${what} · ${pay.toLowerCase()}`, paise: quote.total_paise, alarm: false };
  }
  if (!hasRates) return { caption: "The price is shown in the next step.", detail: null, paise: null, alarm: false };
  const only = checks.length === 1 && checks[0].state === "ok" ? checks[0].estimate : null;
  const what = only ? `${sidesText(only.printedSides)} × ${rupees(only.paisePerSide)}` : `${filesText(totals.files)} · ${sidesText(totals.sides)}`;
  return { caption: "About", detail: what, paise: totals.paise, alarm: false };
}

export function PriceFooter(props: PriceFooterProps) {
  const { stage, working, error, onPrice, onSend } = props;
  const w = words(props);
  const spoken = [w.caption, w.paise !== null ? `${formatMoney(w.paise).replace("₹", "")} rupees` : null, w.detail].filter(Boolean).join(", ");
  const sending = stage.kind === "exact";
  return (
    <>
      {error ? <Note tone="error">{error}</Note> : null}
      <View style={styles.row} accessible accessibilityLabel={spoken} accessibilityLiveRegion="polite" testID="price">
        <View style={styles.words}>
          <Text variant="meta" strong tone={w.alarm ? "err" : w.paise === null ? "muted" : "ink"}>{w.caption}</Text>
          {w.detail ? <Text variant="meta">{w.detail}</Text> : null}
        </View>
        {w.paise !== null ? <Money paise={w.paise} variant="title" testID="amount" /> : null}
      </View>
      <Button
        variant="primary" size="lg" fullWidth
        label={sending ? "Send to shop" : "See exact price"}
        disabled={stage.kind === "blocked" || stage.kind === "empty"} loading={working !== null}
        onPress={sending ? onSend : onPrice}
      />
    </>
  );
}

const styles = StyleSheet.create({
  // the height of two small lines, kept whatever is shown, so the button never moves
  row: { flexDirection: "row", alignItems: "center", gap: space.md, minHeight: 44 },
  words: { flex: 1, minWidth: 0 },
});
