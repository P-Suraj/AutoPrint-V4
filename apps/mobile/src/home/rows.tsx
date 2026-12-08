// The small pieces of the home screen: a titled list, a shop used before, an order sent from this phone,
// and the three steps shown to someone who has not used the app yet.
import { Children, type ReactNode } from "react";
import { StyleSheet, View } from "react-native";
import type { SavedOrder, SavedShop } from "../store";
import { monoFont, radius, space, TOUCH, useTheme } from "../theme";
import { Card, FadeInUp, Icon, PressableScale, Skeleton, Text, type IconName } from "../ui";
import { isFinished, orderLine, type OrderView } from "./orders";

/** A small label and, under it, one card whose rows are divided by hairlines. */
export function Section({ title, children }: { title: string; children: ReactNode }) {
  const { colors: c } = useTheme();
  const rows = Children.toArray(children);
  return (
    <FadeInUp style={styles.section}>
      <Text variant="eyebrow" accessibilityRole="header">{title}</Text>
      <Card style={styles.list}>
        {rows.map((row, i) => (
          <View key={i} style={i > 0 && { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: c.line }}>{row}</View>
        ))}
      </Card>
    </FadeInUp>
  );
}

function Remove({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <PressableScale accessibilityLabel={label} onPress={onPress} style={styles.remove}>
      <Icon name="x" size={18} tone="muted" />
    </PressableScale>
  );
}

export function ShopRow({ shop, onOpen, onForget }: { shop: SavedShop; onOpen: () => void; onForget: () => void }) {
  const { colors: c } = useTheme();
  return (
    <View style={styles.row}>
      <PressableScale accessibilityLabel={`Print at ${shop.name}, shop code ${shop.code}`} onPress={onOpen} style={styles.open}>
        <View style={[styles.badge, { backgroundColor: c.brandSoft }]}><Icon name="printer" size={20} tone="brand" /></View>
        <View style={styles.words}>
          <Text strong>{`Print at ${shop.name}`}</Text>
          <Text variant="meta" style={styles.mono}>{shop.code}</Text>
        </View>
      </PressableScale>
      <Remove label={`Forget ${shop.name}`} onPress={onForget} />
    </View>
  );
}

/** One order. `view` is what the server last said (nothing yet while it is being asked); `failed`: it could not be asked. */
export function OrderRow({ order, view, failed, onOpen, onRemove }: { order: SavedOrder; view: OrderView | undefined; failed: boolean; onOpen: () => void; onRemove: () => void }) {
  const { colors: c } = useTheme();
  const line = orderLine(view, failed);
  const done = !!view && isFinished(view);
  return (
    <View style={styles.row}>
      <PressableScale accessibilityLabel={`Order ${order.code} at ${order.shopName}. ${line}`} onPress={onOpen} style={styles.open}>
        <View style={[styles.code, { backgroundColor: done ? c.sunken : c.brandSoft }]}>
          <Text strong tone={done ? "muted" : "brand"} style={styles.codeText}>{order.code}</Text>
        </View>
        <View style={styles.words}>
          {view || failed ? <Text strong>{line}</Text> : <Skeleton width="70%" height={18} style={styles.waiting} />}
          <Text variant="meta">{order.shopName}</Text>
        </View>
        {done ? null : <Icon name="chevron-right" tone="muted" />}
      </PressableScale>
      {done ? <Remove label={`Remove order ${order.code} from this phone`} onPress={onRemove} /> : null}
    </View>
  );
}

const STEPS: { icon: IconName; title: string; text: string }[] = [
  { icon: "map-pin", title: "Find the shop", text: "Type the code on the sign at the counter, or scan it." },
  { icon: "file-text", title: "Choose your PDF", text: "Set copies and colour. You see the price before you send." },
  { icon: "shopping-bag", title: "Collect at the counter", text: "The shop prints it. Say your order code to collect." },
];

/** For someone new: the whole journey in three short lines. */
export function HowItWorks() {
  const { colors: c } = useTheme();
  return (
    <FadeInUp style={styles.section}>
      <Text variant="eyebrow" accessibilityRole="header">How it works</Text>
      <View style={styles.steps}>
        {STEPS.map((s, i) => (
          <View key={s.title} accessible accessibilityLabel={`Step ${i + 1}. ${s.title}. ${s.text}`} style={styles.step}>
            <View style={[styles.badge, { backgroundColor: c.brandSoft }]}><Icon name={s.icon} size={20} tone="brand" /></View>
            <View style={styles.words}>
              <Text strong>{s.title}</Text>
              <Text variant="meta">{s.text}</Text>
            </View>
          </View>
        ))}
      </View>
    </FadeInUp>
  );
}

const styles = StyleSheet.create({
  section: { gap: space.sm },
  list: { paddingVertical: space.xs, paddingLeft: space.lg, paddingRight: space.xs, gap: 0 },
  row: { flexDirection: "row", alignItems: "center" },
  open: { flex: 1, flexDirection: "row", alignItems: "center", gap: space.md, minHeight: TOUCH + space.lg, paddingVertical: space.md, paddingRight: space.md },
  words: { flex: 1, gap: 2 },
  badge: { width: 40, height: 40, borderRadius: radius.control, alignItems: "center", justifyContent: "center" },
  remove: { width: TOUCH, height: TOUCH, alignItems: "center", justifyContent: "center", borderRadius: radius.pill },
  mono: { fontFamily: monoFont, letterSpacing: 1 },
  code: { minWidth: 64, paddingVertical: space.sm, paddingHorizontal: space.sm, borderRadius: radius.control, alignItems: "center" },
  codeText: { fontFamily: monoFont, letterSpacing: 1.5, fontWeight: "700" },
  waiting: { marginVertical: 3 },
  steps: { gap: space.lg, paddingTop: space.xs },
  step: { flexDirection: "row", alignItems: "center", gap: space.md },
});
