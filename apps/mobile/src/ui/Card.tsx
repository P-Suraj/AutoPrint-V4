import type { ReactNode } from "react";
import { StyleSheet, View, type StyleProp, type ViewStyle } from "react-native";
import Animated from "react-native-reanimated";
import { lift, radius, space, useTheme } from "../theme";
import { useFadeInUp } from "./motion";
import { Icon, type IconName } from "./Icon";
import { Text } from "./Text";

export type CardProps = { children: ReactNode; style?: StyleProp<ViewStyle>; testID?: string };

/** A white surface that floats a little off the page (a hairline in the dark). Children are spaced 12 dp apart. */
export function Card({ children, style, testID }: CardProps) {
  const t = useTheme();
  const c = t.colors;
  const flat = t.scheme === "light" && !t.onHero;
  return <View testID={testID} style={[styles.card, { backgroundColor: c.card, borderColor: flat ? "transparent" : c.line }, lift(t), style]}>{children}</View>;
}

export type NoteProps = {
  /** info: something to know. warn: something to check. error: something went wrong (read out at once). */
  tone?: "info" | "warn" | "error";
  /** One or two plain sentences. */
  children: ReactNode;
  /** A short bold first line, when the sentence needs one. */
  title?: string;
  testID?: string;
};

const NOTE_ICON: Record<NonNullable<NoteProps["tone"]>, IconName> = { info: "info", warn: "alert-triangle", error: "alert-circle" };

/** A message in the flow of the page. This is how every error is shown: `<Note tone="error">{errorMessage(e)}</Note>`. */
export function Note({ tone = "info", children, title, testID }: NoteProps) {
  const { colors: c } = useTheme();
  const look = {
    info: { bg: c.brandSoft, text: "ink", icon: "brand" },
    warn: { bg: c.warnSoft, text: "ink", icon: "warn" },
    error: { bg: c.errSoft, text: "err", icon: "err" },
  } as const;
  const l = look[tone];
  return (
    <View
      testID={testID} accessible accessibilityRole={tone === "error" ? "alert" : "text"}
      accessibilityLiveRegion={tone === "error" ? "assertive" : "none"}
      style={[styles.note, { backgroundColor: l.bg }]}
    >
      <View style={styles.noteIcon}><Icon name={NOTE_ICON[tone]} size={18} tone={l.icon} /></View>
      <View style={styles.noteText}>
        {title ? <Text strong tone={l.text}>{title}</Text> : null}
        <Text variant="meta" tone={l.text} style={styles.noteBody}>{children}</Text>
      </View>
    </View>
  );
}

/** Children rise 8 dp and fade in once, when they first appear. `delay` staggers a short list (keep under 200 ms). */
export function FadeInUp({ children, delay = 0, style }: { children: ReactNode; delay?: number; style?: StyleProp<ViewStyle> }) {
  const rise = useFadeInUp(delay);
  return <Animated.View style={[style, rise]}>{children}</Animated.View>;
}

const styles = StyleSheet.create({
  card: { borderWidth: 1, borderRadius: radius.card, padding: 20, gap: space.md },
  note: { flexDirection: "row", gap: space.md, paddingVertical: space.md, paddingHorizontal: 14, borderRadius: radius.control },
  noteIcon: { paddingTop: 1 },
  noteText: { flex: 1, gap: 2 },
  noteBody: { fontSize: 15, lineHeight: 21 },
});
