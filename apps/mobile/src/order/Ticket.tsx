// The top of the order screen: the shop, the code to say at the counter, and what is owed or paid.
// When every file has been sent to the printer the card turns green, once and calmly: the one celebrated moment.
import { useEffect } from "react";
import { StyleSheet, View } from "react-native";
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from "react-native-reanimated";
import { motion, radius, space, useTheme } from "../theme";
import { Card, FadeInUp, Icon, Text, timing, useReducedMotion } from "../ui";

export type TicketProps = {
  shopName: string;
  code: string;
  /** Every file is sent to the printer. */
  done: boolean;
  /** Show "Say this code at the counter". */
  sayCode: boolean;
  /** "₹6": the order is paid at the counter. */
  payAtCounter: string | null;
  /** "Paid by UPI · ₹6": only when the server says paid. */
  paidLine: string | null;
};

export function Ticket({ shopName, code, done, sayCode, payAtCounter, paidLine }: TicketProps) {
  const { colors: c } = useTheme();
  const reduced = useReducedMotion();
  const green = useSharedValue(done ? 1 : 0);
  useEffect(() => {
    green.value = reduced ? (done ? 1 : 0) : withTiming(done ? 1 : 0, timing(motion.slow));
  }, [done, reduced, green]);
  const wash = useAnimatedStyle(() => ({ opacity: green.value }));
  const spoken = code.split("").join(" ");
  return (
    <Card testID="ticket">
      {/* the green state lies over the card and only its opacity moves */}
      <Animated.View pointerEvents="none" style={[styles.wash, { backgroundColor: c.okSoft, borderColor: c.ok }, wash]} />
      <Text variant="eyebrow" numberOfLines={1}>{shopName}</Text>
      <View style={styles.codeRow} accessible accessibilityRole="header" accessibilityLabel={`Order ${spoken}`}>
        <Text variant="heading" tone="muted" style={styles.orderWord}>Order</Text>
        <Text variant="code" selectable>{code}</Text>
      </View>
      {done ? (
        <FadeInUp key="ready" style={styles.line}>
          <Icon name="check-circle" size={18} tone="ok" />
          <Text strong tone="ok" accessibilityLiveRegion="polite">Ready to collect</Text>
        </FadeInUp>
      ) : null}
      {sayCode ? <Text variant="meta">Say this code at the counter</Text> : null}
      {payAtCounter ? (
        <View style={[styles.money, { borderTopColor: c.line }]} accessible accessibilityLabel={`${payAtCounter.replace("₹", "")} rupees, pay at the counter`}>
          <Text variant="meta" tone="ink">Pay at the counter</Text>
          <Text variant="heading">{payAtCounter}</Text>
        </View>
      ) : null}
      {paidLine ? (
        <View style={[styles.money, styles.paid, { borderTopColor: c.line }]}>
          <View style={[styles.tick, { backgroundColor: c.ok }]}><Icon name="check" size={12} color="#ffffff" /></View>
          <Text variant="meta" tone="ink" strong>{paidLine}</Text>
        </View>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  wash: { position: "absolute", top: -1, right: -1, bottom: -1, left: -1, borderRadius: radius.card, borderWidth: 1 },
  codeRow: { flexDirection: "row", alignItems: "baseline", flexWrap: "wrap", columnGap: space.md },
  orderWord: { fontWeight: "600" },
  line: { flexDirection: "row", alignItems: "center", gap: space.sm },
  money: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: space.md, paddingTop: space.md, borderTopWidth: StyleSheet.hairlineWidth },
  paid: { justifyContent: "flex-start", gap: space.sm },
  tick: { width: 20, height: 20, borderRadius: 10, alignItems: "center", justifyContent: "center" },
});
