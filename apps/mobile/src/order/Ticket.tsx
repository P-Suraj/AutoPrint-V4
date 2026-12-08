// The top of the order screen, on the navy band: the shop, the code to say at the counter, where the order is,
// and what is owed. When every file has been sent to the printer a green tick settles in: the one celebrated moment.
import { StyleSheet, View } from "react-native";
import { radius, space, useTheme } from "../theme";
import { FadeInUp, SuccessMark, Text } from "../ui";
import type { Headline } from "./logic";

export type TicketProps = {
  shopName: string;
  code: string;
  /** Every file is sent to the printer. */
  done: boolean;
  /** Show "Say this code at the counter". */
  sayCode: boolean;
  /** "₹6": still to pay (at the counter, or by the optional UPI link below). */
  payAtCounter: string | null;
  headline: Headline;
};

export function Ticket({ shopName, code, done, sayCode, payAtCounter, headline }: TicketProps) {
  const { colors: c } = useTheme();
  const spoken = code.split("").join(" ");
  const dot = { wait: c.brandInk, go: c.brandInk, done: c.okInk, hold: c.warn, off: c.muted }[headline.tone];
  return (
    <View testID="ticket" style={styles.ticket}>
      <View style={styles.top}>
        <View style={styles.fill}>
          <Text variant="eyebrow" numberOfLines={1}>{shopName}</Text>
          <View style={[styles.chip, { backgroundColor: c.sunken }]}>
            <View style={[styles.dot, { backgroundColor: dot }]} />
            {/* keyed: a new state rises in softly instead of snapping */}
            <FadeInUp key={headline.text}>
              <Text variant="meta" strong tone="ink" accessibilityLiveRegion="polite">{headline.text}</Text>
            </FadeInUp>
          </View>
        </View>
        {done ? <SuccessMark size={52} /> : null}
      </View>

      <View accessible accessibilityRole="header" accessibilityLabel={`Order ${spoken}`}>
        <Text variant="meta">{sayCode ? "Say this code at the counter" : "Order"}</Text>
        <Text variant="code" selectable style={styles.code}>{code}</Text>
      </View>

      {payAtCounter ? (
        <View style={[styles.money, { borderTopColor: c.line }]} accessible accessibilityLabel={`${payAtCounter.replace("₹", "")} rupees to pay`}>
          <Text variant="meta">To pay</Text>
          <Text variant="display" style={styles.amount}>{payAtCounter}</Text>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  ticket: { gap: space.lg, paddingTop: space.xs },
  top: { flexDirection: "row", alignItems: "flex-start", gap: space.md },
  fill: { flex: 1, gap: space.sm },
  chip: { alignSelf: "flex-start", flexDirection: "row", alignItems: "center", gap: space.sm, paddingVertical: 6, paddingHorizontal: space.md, borderRadius: radius.pill },
  dot: { width: 8, height: 8, borderRadius: 4 },
  code: { fontSize: 44, lineHeight: 52, letterSpacing: 8 },
  money: { flexDirection: "row", alignItems: "baseline", justifyContent: "space-between", paddingTop: space.lg, borderTopWidth: StyleSheet.hairlineWidth },
  amount: { fontSize: 32, lineHeight: 38 },
});
