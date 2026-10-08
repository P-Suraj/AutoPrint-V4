// One file of the order: where it is, in the server's own words, and the four-step track while it is on its way.
// Redrawn only when its own status or wording changes, not on every question to the server.
import { memo } from "react";
import { StyleSheet, View } from "react-native";
import { space, useTheme } from "../theme";
import { Card, FadeInUp, Icon, StatusTrack, Text, stepsDone, type IconName, type Tone as TextTone } from "../ui";
import { TONE, type JobStatus, type Tone } from "./logic";

const ICON: Record<Tone, IconName> = { wait: "clock", go: "printer", done: "check", hold: "alert-triangle", bad: "alert-circle", off: "x" };
// the mark and the words of a card share the one colour of its tone
const INK: Record<Tone, TextTone> = { wait: "ink", go: "ink", done: "ok", hold: "warn", bad: "err", off: "muted" };
const MARK: Record<Tone, TextTone> = { wait: "brand", go: "brand", done: "ok", hold: "warn", bad: "err", off: "muted" };

export type JobCardProps = {
  status: JobStatus;
  /** The server's `customer_message`. It never says "printed". */
  message: string;
  name: string;
  /** "Collect ₹6 back at the counter", "Refund on its way"... */
  refund?: string | null;
};

export const JobCard = memo(function JobCard({ status, message, name, refund }: JobCardProps) {
  const { colors: c } = useTheme();
  const tone = TONE[status];
  const soft = { wait: c.brandSoft, go: c.brandSoft, done: c.okSoft, hold: c.warnSoft, bad: c.errSoft, off: c.sunken }[tone];
  const done = stepsDone(status);
  return (
    <Card testID="job">
      <View style={styles.row}>
        <View style={[styles.art, { backgroundColor: soft }]}><Icon name={ICON[tone]} size={22} tone={MARK[tone]} /></View>
        <View style={styles.words}>
          {/* keyed by status: a change of state rises in softly instead of snapping */}
          <FadeInUp key={status}>
            <Text strong tone={INK[tone]} accessibilityLiveRegion="polite">{message}</Text>
          </FadeInUp>
          <Text variant="meta" numberOfLines={1} ellipsizeMode="middle">{name}</Text>
          {refund ? <Text variant="meta" tone="ink" strong>{refund}</Text> : null}
        </View>
      </View>
      {done !== null ? <View style={styles.track}><StatusTrack done={done} /></View> : null}
    </Card>
  );
});

const styles = StyleSheet.create({
  row: { flexDirection: "row", alignItems: "flex-start", gap: space.md },
  art: { width: 44, height: 44, borderRadius: 22, alignItems: "center", justifyContent: "center" },
  words: { flex: 1, gap: 2 },
  track: { paddingTop: space.xs },
});
