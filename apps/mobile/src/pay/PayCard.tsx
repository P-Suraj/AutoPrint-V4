// The payment card of the order screen: draws one `PayBox`. It decides nothing; `payBox` and `usePayment` do.
import { StyleSheet, View } from "react-native";
import { space, useTheme } from "../theme";
import { Button, Card, FadeInUp, Icon, Money, Note, Text, type IconName } from "../ui";
import { WORDS, type PayBox } from "./payBox";

export type PayCardProps = {
  box: PayBox;
  /** Something the payment could not do, in plain words (from `usePayment().error`). */
  error: string | null;
  onPay: () => void;
  onTell: () => void;
  onNotPaid: () => void;
};

function Mark({ icon, tone }: { icon: IconName; tone: "ok" | "brand" }) {
  const { colors: c } = useTheme();
  return (
    <View style={[styles.mark, { backgroundColor: tone === "ok" ? c.okSoft : c.brandSoft }]}>
      <Icon name={icon} size={20} tone={tone} />
    </View>
  );
}

/** A state the customer only reads: a mark, one strong line and one quiet line. Read out when it arrives. */
function Said({ icon, tone, title, line }: { icon: IconName; tone: "ok" | "brand"; title: string; line?: string }) {
  return (
    <View style={styles.row} accessible accessibilityRole="text" accessibilityLiveRegion="polite" accessibilityLabel={line ? `${title} ${line}` : title}>
      <Mark icon={icon} tone={tone} />
      <View style={styles.words}>
        <Text strong>{title}</Text>
        {line ? <Text variant="meta">{line}</Text> : null}
      </View>
    </View>
  );
}

export function PayCard({ box, error, onPay, onTell, onNotPaid }: PayCardProps) {
  if (box.kind === "none") return null;
  const problem = error ? <Note tone="error">{error}</Note> : null;

  if (box.kind === "pay") {
    return (
      <Card testID="pay-card">
        {box.amountPaise !== null ? (
          <View style={styles.amount}>
            <Text variant="eyebrow">To pay</Text>
            <Money paise={box.amountPaise} variant="title" />
          </View>
        ) : null}
        {box.note ? <Note tone={box.noteTone}>{box.note}</Note> : null}
        <Button variant="primary" size="lg" fullWidth label={box.label} loading={box.busy} onPress={onPay} />
        <Text variant="meta">{box.hint}</Text>
        {box.alreadyPaid ? <Button variant="link" label={WORDS.alreadyPaid} onPress={onTell} /> : null}
        {problem}
      </Card>
    );
  }

  if (box.kind === "ask") {
    return (
      <Card testID="pay-card">
        {/* keyed so the question rises in once, when it replaces the pay button */}
        <FadeInUp key="ask" style={styles.stack}>
          <View style={styles.lines}>
            <Text variant="heading" accessibilityLiveRegion="polite">{WORDS.ask}</Text>
            <Text variant="meta">{WORDS.askWhy}</Text>
          </View>
          <Button variant="primary" size="lg" fullWidth label={WORDS.yes} loading={box.busy} onPress={onTell} />
          <Button fullWidth label={WORDS.no} disabled={box.busy} onPress={onNotPaid} />
          {problem}
        </FadeInUp>
      </Card>
    );
  }

  if (box.kind === "unsent") {
    return (
      <Card testID="pay-card">
        <View style={styles.lines}>
          <Text variant="heading">{WORDS.unsent}</Text>
          <Text variant="meta">Do not pay again.</Text>
        </View>
        {problem}
        <Button variant="primary" size="lg" fullWidth label={WORDS.tellAgain} loading={box.busy} onPress={onTell} />
      </Card>
    );
  }

  return (
    <Card testID="pay-card">
      <FadeInUp key={box.kind} style={styles.stack}>
        {box.kind === "said" ? <Said icon="check" tone="ok" title={box.title} line={WORDS.shopSees} />
          : box.kind === "checking" ? <Said icon="clock" tone="brand" title={WORDS.checking} line={WORDS.shopSees} />
          : box.kind === "confirming" ? <Said icon="clock" tone="brand" title={WORDS.confirming} />
          : <Text accessibilityLiveRegion="polite">{box.text}</Text>}
        {problem}
      </FadeInUp>
    </Card>
  );
}

const styles = StyleSheet.create({
  amount: { flexDirection: "row", alignItems: "baseline", justifyContent: "space-between", gap: space.md },
  row: { flexDirection: "row", alignItems: "center", gap: space.md },
  words: { flex: 1, gap: 2 },
  lines: { gap: 2 },
  stack: { gap: space.md },
  mark: { width: 40, height: 40, borderRadius: 20, alignItems: "center", justifyContent: "center" },
});
