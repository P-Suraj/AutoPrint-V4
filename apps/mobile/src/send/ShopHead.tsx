import { StyleSheet, View } from "react-native";
import type { Schemas } from "../api";
import { radius, space, useTheme } from "../theme";
import { Icon, Screen, Skeleton, Text, TopBar, type IconName } from "../ui";

// The app only learns of a UPI pay link after sending (H-33), so before that it promises no more than this.
export const PAY_LINE = "Pay when you collect";

function Fact({ icon, children }: { icon: IconName; children: string }) {
  return (
    <View style={styles.fact}>
      <Icon name={icon} size={16} tone="muted" />
      <Text variant="meta" style={styles.grow}>{children}</Text>
    </View>
  );
}

/** Whose shop this is, whether its computer is on, what it prints and how it is paid. */
export function ShopHead({ shop, colourOk }: { shop: Schemas["ShopPublic"]; colourOk: boolean }) {
  const { colors: c } = useTheme();
  const on = shop.agent_online;
  return (
    <View style={styles.head}>
      <View>
        <Text variant="eyebrow">Print at</Text>
        <Text variant="title">{shop.name}</Text>
      </View>
      <View style={[styles.pill, { backgroundColor: on ? c.okSoft : c.warnSoft }]}>
        <View style={[styles.dot, { backgroundColor: on ? c.ok : c.warn }]} />
        <Text variant="meta" strong tone={on ? "ok" : "warn"}>{on ? "Open for prints" : "Shop computer offline"}</Text>
      </View>
      <View style={styles.facts}>
        <Fact icon="droplet">{colourOk ? "Colour and black and white" : "Black and white only"}</Fact>
        <Fact icon="credit-card">{PAY_LINE}</Fact>
      </View>
    </View>
  );
}

/** The whole shop screen in the shape of what is coming, for the first load. */
export function ShopSkeleton() {
  return (
    <Screen
      topBar={<TopBar back />}
      hero={
        <View style={styles.head} accessible accessibilityLabel="Loading the shop">
          <Skeleton width={72} height={12} />
          <Skeleton width="70%" height={30} />
          <Skeleton width={150} height={28} radius={radius.pill} />
        </View>
      }
    >
      <Skeleton height={190} radius={radius.card} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  head: { gap: space.md },
  pill: { alignSelf: "flex-start", flexDirection: "row", alignItems: "center", gap: space.sm, paddingVertical: 6, paddingHorizontal: space.md, borderRadius: radius.pill },
  dot: { width: 8, height: 8, borderRadius: 4 },
  facts: { gap: 6 },
  fact: { flexDirection: "row", alignItems: "center", gap: space.sm },
  grow: { flex: 1 },
});
